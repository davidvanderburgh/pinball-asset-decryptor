"""PAD-2660: the agent panel finds the Codex that the ChatGPT app has inside, and one in a folder the user picks."""
import os
import subprocess
import sys

import pytest

from pinball_decryptor.webui import agent_setup as AS
from tests.webui_harness import web_app

WIN = os.name == "nt"
EXE = ".exe" if WIN else ""
windows = pytest.mark.skipif(not WIN, reason="where the Windows app keeps it")


@pytest.fixture(autouse=True)
def pc(tmp_path, monkeypatch):
    """A PC of its own, with no agent on it."""
    home = tmp_path / "me"
    local = home / "AppData" / "Local"
    local.mkdir(parents=True)
    monkeypatch.setattr(AS, "_home", lambda: str(home))
    monkeypatch.setattr(AS, "_roaming", lambda *p: str(home.joinpath("roaming", *p)))
    monkeypatch.setattr(AS, "_registry_path", lambda: [])
    monkeypatch.setattr(AS, "POINTED", {})
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    if not WIN:                                     # these are looked in as well, and may hold a real agent
        real = AS._panel_path
        monkeypatch.setattr(AS, "_panel_path", lambda: os.pathsep.join(
            d for d in real().split(os.pathsep) if d not in ("/opt/homebrew/bin", "/usr/local/bin")))
    return local


def program(folder, name="codex", age=0, host=False):
    folder.mkdir(parents=True, exist_ok=True)
    for n in [name] + (["codex-code-mode-host"] if host else []):
        f = folder / (n + EXE)
        f.write_text("")
        f.chmod(0o755)
        os.utime(f, (2_000_000_000 - age,) * 2)
    return str(folder / (name + EXE))


def row(key="codex"):
    return next(a for a in AS.panel_agents() if a["key"] == key)


@windows
def test_the_chatgpt_apps_copy_is_found(pc):
    assert not row()["found"]
    bin_ = pc / "OpenAI" / "Codex" / "bin"
    bare = program(bin_, age=0)
    assert row()["path"] == bare                                    # better than nothing
    program(bin_ / ".staging-1", host=True)
    program(bin_ / "aaaa", age=5)
    program(bin_ / "bbbb", age=900, host=True)
    best = program(bin_ / "cccc", age=100, host=True)
    assert row()["path"] == best and AS.panel_command("codex") == ("codex", [best])
    assert AS._which("codex") == best                               # Connect an agent finds it too
    cli = program(pc / "Programs" / "OpenAI" / "Codex" / "bin")
    assert row()["path"] == cli


@windows
def test_a_copy_in_the_apps_own_storage_is_found(pc):
    exe = program(pc / "Packages" / "OpenAI.Codex_2p2nqsd0c76g0" / "LocalCache" / "Local" / "OpenAI" / "Codex" / "bin" / "aa")
    assert row()["path"] == exe and AS.panel_signin("codex")["app"]


@pytest.mark.skipif(WIN, reason="a Mac's paths")
def test_the_mac_apps_copy_is_found(pc, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    inside = os.path.join(AS._home(), "Applications", "ChatGPT.app", "Contents", "Resources")
    from pathlib import Path
    old = program(Path(inside))
    assert old in AS._codex_places() and AS.find_program("codex")
    new = program(Path(inside) / "codex-cli" / "bin")
    places = AS._codex_places()
    assert places.index(new) < places.index(old)


def test_the_one_on_the_path_comes_first(pc, tmp_path, monkeypatch):
    program(pc / "OpenAI" / "Codex" / "bin" / "aa", host=True)
    on_path = program(tmp_path / "cli")
    monkeypatch.setenv("PATH", str(tmp_path / "cli"))
    assert row()["path"].lower() == on_path.lower()
    assert AS.panel_signin("codex") == {"label": "Codex (ChatGPT)", "command": "codex login", "powershell": False, "app": False}


def test_one_installed_while_pad_was_open_is_found(tmp_path, monkeypatch):
    exe = program(tmp_path / "new", "goose")
    assert not row("goose")["found"]
    monkeypatch.setattr(AS, "_registry_path", lambda: [str(tmp_path / "new")])
    assert row("goose")["path"].lower() == exe.lower()
    assert str(tmp_path / "new") in AS.panel_env()["PATH"]


@windows
def test_the_registry_path_is_read():
    import importlib
    fresh = importlib.util.module_from_spec(AS.__spec__)
    AS.__spec__.loader.exec_module(fresh)
    got = fresh._registry_path()
    assert any("system32" in d.lower() for d in got) and not any("%systemroot%" in d.lower() for d in got)


@windows
def test_a_command_for_a_terminal_that_does_not_know_codex(pc, tmp_path):
    exe = program(pc / "OpenAI" / "Codex" / "bin" / "aa")
    s = AS.panel_signin("codex")
    assert s["app"] and exe in s["command"] and s["command"].endswith(" login")
    assert s["powershell"] == (" " in exe)
    hand = AS.by_hand("codex")
    assert exe in hand["text"] and ("PowerShell" in hand["where"]) == (" " in exe)
    spaced = program(tmp_path / "two words")
    AS.POINTED = {"codex": spaced}
    s = AS.panel_signin("codex")
    assert s == {"label": "Codex (ChatGPT)", "command": '& "%s" login' % spaced, "powershell": True, "app": False}
    assert AS.by_hand("codex")["where"] == "Run this in PowerShell:"
    # and PowerShell takes it: a stand-in that prints what it was given
    bat = tmp_path / "two words" / "say.cmd"
    bat.write_text("@echo got %1\n")
    said = subprocess.run([r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-Command",
                           s["command"].replace(spaced, str(bat))], capture_output=True, text=True, timeout=60)
    assert "got login" in said.stdout


@windows
def test_why_a_chatgpt_app_gives_no_agent(pc):
    assert AS.chatgpt_hint() == ""
    (pc / "Packages" / "OpenAI.ChatGPT-Desktop_2p2nqsd0c76g0").mkdir(parents=True)
    assert "ChatGPT Classic" in AS.chatgpt_hint()
    (pc / "Packages" / "OpenAI.Codex_2p2nqsd0c76g0").mkdir()
    assert "open it again" in AS.chatgpt_hint()
    program(pc / "OpenAI" / "Codex" / "bin" / "aa")
    assert AS.chatgpt_hint() == ""


def test_a_folder_is_searched(tmp_path):
    root = tmp_path / "apps"
    program(root / "ChatGPT" / "bin", age=0)
    best = program(root / "ChatGPT" / "bin" / "aa", age=50, host=True)
    goose = program(root, "goose")
    program(root / "old", "goose")
    program(root / "WindowsApps" / "x", "qwen")
    program(root.joinpath(*"1234567"), "gemini")                    # too far down
    (root / "opencode").mkdir()                                     # a folder, not a program
    assert AS.search_folder(str(root)) == {"codex": best, "goose": goose}
    assert AS.search_folder(str(root / "ChatGPT" / "bin" / "aa")) == {"codex": best}
    assert AS.search_folder(str(root / "old" / "none")) == {}


def test_a_folder_too_big_to_search_ends(tmp_path, monkeypatch):
    monkeypatch.setattr(AS, "SEARCH_MOST", 5)
    for n in range(10):
        (tmp_path / "big" / str(n)).mkdir(parents=True)
    program(tmp_path / "big" / "3", "goose")
    assert AS.search_folder(str(tmp_path / "big")) == {}


def test_the_panel_uses_the_folder_the_user_picks(tmp_path, monkeypatch):
    exe = program(tmp_path / "apps" / "deep", "goose")
    empty = tmp_path / "empty"
    empty.mkdir()
    answer = []
    from pinball_decryptor.webui import compat
    monkeypatch.setattr(compat.filedialog, "askdirectory", lambda **k: answer[0])
    with web_app(tmp_path) as w:
        assert w.call("agentpanel.look") == []
        answer[:] = [""]
        assert w.call("agentpanel.point") is None
        answer[:] = [str(empty)]
        with pytest.raises(Exception, match="No agent that PAD can use.*codex"):
            w.call("agentpanel.point")
        assert AS.POINTED == {}
        answer[:] = [str(tmp_path / "apps")]
        assert w.call("agentpanel.point") == {"key": "goose", "names": ["Goose"]}
        w.drain()
        first = w.state("agentpanel")["agents"][0]
        assert first["key"] == "goose" and first["path"] == exe
        assert w.call("agentpanel.look") == []                      # nothing new
        assert w.window.service("agentpanel")._pref("agent_panel_folders", dict) == {"goose": exe}
        AS.POINTED = {}
        type(w.window.service("agentpanel"))(w.window)              # the next start of the app
        assert AS.panel_command("goose") == ("acp", [exe, "acp"])
        os.remove(exe)
        assert not row("goose")["found"]                            # gone: not offered
