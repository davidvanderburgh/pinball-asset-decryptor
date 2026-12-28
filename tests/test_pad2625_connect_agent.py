"""PAD-2625, David: "We should have the app point users to using the MCP as well, and if they are unsure how to use that,
then help them set it up".  Connect an AI agent adds PAD to an agent's MCP servers without harming what is there, shows
when an agent has really connected, and an agent can write a light show through the server.
"""
import json
import os
import subprocess
import sys
import time

import pytest

from pinball_decryptor import mcp
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.webui import agent_link, agent_setup as AS
from pinball_decryptor.webui.rpc import RpcError
from pinball_decryptor.webui.shellx_agent import AgentMixin
from pinball_decryptor.webui.tabs import lights as LT
from tests.test_pad1516_copy_shows import _Win
from tests.test_pad2625_show_words import BASE, GOOD, LIGHTS
from tests.test_pad844_agent_mcp import _Running, _patch_link, _tool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """No test here may reach the real agents of the PC it runs on."""
    h = tmp_path / "home dir"
    h.mkdir()
    for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "COPILOT_HOME"):
        monkeypatch.setenv(k, str(h / k.lower()) if k not in ("HOME", "USERPROFILE") else str(h))
    monkeypatch.setattr(AS, "_which", lambda name: None)
    agent_link._seen.clear()
    yield h
    agent_link._seen.clear()


def _entry(path):
    return json.loads(open(path, encoding="utf-8").read())["mcpServers"][AS.NAME]


@pytest.mark.parametrize("key", ["claude_desktop", "cursor", "vscode"])
def test_pad_is_added_beside_what_is_there(key):
    path = AS.AGENTS[key]["files"]()[0]
    os.makedirs(os.path.dirname(path))
    before = {"theme": "dárk", "mcpServers": {"mine": {"command": "x", "args": ["1"]}}}
    with open(path, "w", encoding="utf-8-sig") as f:            # a BOM, as Notepad writes it
        json.dump(before, f)
    raw = open(path, "rb").read()
    assert AS.added(key) == ""
    assert "open it again" in AS.add(key)
    now = json.loads(open(path, encoding="utf-8").read())
    assert now["theme"] == "dárk" and now["mcpServers"]["mine"] == before["mcpServers"]["mine"]
    assert AS.added(key) == "yes" and open(path + AS.KEPT, "rb").read() == raw
    now["mcpServers"][AS.NAME]["command"] = "C:/old/python.exe"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(now, f)
    assert AS.added(key) == "old"
    AS.add(key)
    assert AS.added(key) == "yes" and open(path + AS.KEPT, "rb").read() == raw      # the first copy stays
    AS.remove(key)
    assert json.loads(open(path, encoding="utf-8").read()) == before and AS.added(key) == ""


def test_an_agent_with_no_file_yet_gets_one():
    AS.add("cursor")
    path = AS.AGENTS["cursor"]["files"]()[0]
    assert os.listdir(os.path.dirname(path)) == ["mcp.json"] and AS.added("cursor") == "yes"


@pytest.mark.parametrize("text", ['{"mcpServers": {} // mine\n}', "[1]", '{"mcpServers": []}', "{"])
def test_a_file_pad_cannot_read_is_left_alone(text):
    path = AS.AGENTS["cursor"]["files"]()[0]
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        f.write(text)
    with pytest.raises(AS.SetupError, match="by hand"):
        AS.add("cursor")
    assert open(path).read() == text and os.listdir(os.path.dirname(path)) == ["mcp.json"]
    assert AS.added("cursor") == ""


@pytest.mark.skipif(os.name != "nt", reason="the Microsoft Store's Claude Desktop")
def test_the_store_claude_desktops_own_copy_is_written_too():
    pkg = os.path.join(os.environ["LOCALAPPDATA"], "Packages", "Claude_abc", "LocalCache")
    os.makedirs(pkg)
    assert len(AS._claude_desktop_files()) == 1                 # no copy of its own yet: made there it would hide the other
    os.makedirs(os.path.join(pkg, "Roaming", "Claude"))
    files = AS._claude_desktop_files()
    assert len(files) == 2
    AS.add("claude_desktop")
    assert _entry(files[0]) == _entry(files[1]) == AS.server_entry()
    os.remove(files[1])
    assert AS.added("claude_desktop") == "old"


@pytest.mark.parametrize("key,first", [("claude_code", ["claude", "mcp", "add", "--scope", "user", AS.NAME]),
                                       ("codex", ["codex", "mcp", "add", AS.NAME])])
def test_an_agent_with_a_command_is_asked_to_do_it(key, first, monkeypatch):
    ran, listed = [], {}

    def run(args):
        ran.append(args)
        if args[2] == "get":
            return (0, listed["text"]) if listed else (1, "No MCP server found")
        if args[2] == "remove":
            listed.clear()
        if args[2] == "add":
            listed["text"] = "\n".join(args)
        return 0, ""
    monkeypatch.setattr(AS, "_run", run)
    assert AS.added(key) == ""
    AS.add(key)
    want = AS.server_entry()
    add = ran[-1]
    assert add[:len(first)] == first and add[add.index("--") + 1:] == [want["command"]] + want["args"]
    assert AS.added(key) == "yes"
    listed["text"] = "C:/old/python.exe"
    assert AS.added(key) == "old"
    AS.add(key)
    assert [a[2] for a in ran[-3:]] == ["get", "remove", "add"] and AS.added(key) == "yes"
    AS.remove(key)
    assert AS.added(key) == ""


def test_what_an_agents_command_complains_about_is_said(monkeypatch):
    monkeypatch.setattr(AS, "_run", lambda a: (1, "config is locked"))
    with pytest.raises(RpcError, match="Claude Code did not take it: config is locked"):
        AgentMixin.agent_add(None, "claude_code")
    monkeypatch.undo()
    with pytest.raises(AS.SetupError, match="does not know"):
        AS.add("nobody")


def test_the_lines_start_the_server_from_any_folder(tmp_path):
    """Not every agent has a "cwd" setting, so the entry may not need one."""
    e = AS.server_entry()
    assert "cwd" not in e
    ask = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
    r = subprocess.run([e["command"]] + e["args"], input=json.dumps(ask) + "\n", cwd=str(tmp_path), text=True,
                       env=dict(os.environ, **e.get("env", {})), capture_output=True, timeout=60)
    assert json.loads(r.stdout.splitlines()[0])["result"]["serverInfo"]["name"] == AS.NAME, r.stderr


def test_the_apps_own_python_and_the_bundles_need_no_folder(tmp_path, monkeypatch):
    exe = tmp_path / "python" / "python.exe"
    exe.parent.mkdir()
    exe.write_text("")
    (exe.parent / "python312._pth").write_text("..")
    monkeypatch.setattr(sys, "executable", str(exe))
    assert AS.server_entry() == {"command": str(exe), "args": ["-m", "pinball_decryptor.mcp"]}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/tmp/.mount_PADx1/usr/bin/pinball-decryptor")
    monkeypatch.setenv("APPIMAGE", "/home/me/PAD.AppImage")     # the mount folder is another one next time
    assert AS.server_entry() == {"command": "/home/me/PAD.AppImage", "args": ["--mcp"]}


def test_the_window_lists_the_agents_on_this_pc_first(home):
    os.makedirs(str(home / ".cursor"))
    got = AgentMixin.agent_list(None)
    assert got[0]["key"] == "cursor" and got[0]["found"] and not got[1]["found"]
    assert got[-1]["key"] == "other" and not got[-1]["auto"]
    assert {a["key"] for a in got} == set(AS.AGENTS) | {"other"}
    for a in got:
        assert AS.NAME in a["hand"]["text"] and a["after"]


# ------------------------------------------------------------------ who is connected
def test_an_agent_shows_while_it_is_there(tmp_path, monkeypatch):
    _patch_link(monkeypatch, tmp_path)
    monkeypatch.setattr(mcp, "HELLO_AFTER_S", 0.05)
    monkeypatch.setattr(mcp, "HELLO_EVERY_S", 0.05)
    run = _Running(tmp_path)
    r, w = os.pipe()
    try:
        srv = mcp.Server(link=mcp.AppLink(path=run.link), out=open(os.devnull, "w"))
        import threading
        t = threading.Thread(target=srv.serve, args=(os.fdopen(r),), daemon=True)
        t.start()
        pipe = os.fdopen(w, "w")
        pipe.write(json.dumps({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "claude-ai"}}}) + "\n")
        pipe.flush()
        time.sleep(0.3)
        assert agent_link.connected() == []                     # access is off
        agent_link.set_enabled(run.ctx, True)                   # switched on after the agent started
        end = time.monotonic() + 10
        while agent_link.connected() != ["Claude Desktop"] and time.monotonic() < end:
            time.sleep(0.05)
        assert agent_link.connected() == ["Claude Desktop"]
        pipe.close()
    finally:
        run.close()


def test_an_agent_that_closes_or_goes_quiet_is_gone(monkeypatch):
    agent_link.hello("cursor-vscode", "a")
    agent_link.hello("Some\nagent", "b")
    agent_link.hello("cursor-vscode", "c")
    assert agent_link.connected() == ["Cursor", "Some agent"]
    agent_link.hello("Some agent", "b", True)
    assert agent_link.connected() == ["Cursor"]
    now = time.monotonic()
    monkeypatch.setattr(agent_link.time, "monotonic", lambda: now + agent_link.GONE_AFTER_S + 1)
    assert agent_link.connected() == []
    assert mcp.HELLO_EVERY_S * 2 < agent_link.GONE_AFTER_S


def test_the_menu_opens_the_window_and_the_switch_works(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    _patch_link(monkeypatch, tmp_path)
    from pinball_decryptor.webui.server import WebServer
    with web_app(tmp_path, mfr="stern") as w:
        opened = []
        real = w.ctx.bus.publish
        monkeypatch.setattr(w.ctx.bus, "publish",
                            lambda ev, **k: (opened.append(k.get("name")) if ev == "open_dialog" else None, real(ev, **k))[1])
        w.ctx.server = WebServer(w.ctx)
        w.ctx.server.start()
        try:
            menu = [i for i in w.state("shell")["settings_items"] if i.get("label") == "AI agents"][0]["submenu"]
            assert not any(i.get("disabled") for i in menu)     # setting up starts with access still off
            w.call("ui.settings_action", "agent_setup")
            assert opened == ["agent_setup"] and w.call("shellx.agent_status") == {"on": False, "connected": []}
            assert w.call("shellx.agent_access", True) and os.path.exists(agent_link.link_path())
            agent_link.hello("codex-mcp-client", "x")
            assert w.call("shellx.agent_status") == {"on": True, "connected": ["Codex"]}
            assert not w.call("shellx.agent_access", False) and not os.path.exists(agent_link.link_path())
            assert w.call("shellx.agent_status") == {"on": False, "connected": []}
            assert opened == ["agent_setup"]
            w.call("ui.settings_action", "toggle_agent_access")
            assert opened == ["agent_setup"] * 2
        finally:
            w.ctx.server.stop()


# ------------------------------------------------------------------ a light show through the server
def test_an_agent_writes_a_show_the_way_the_request_says(tmp_path, monkeypatch):
    _patch_link(monkeypatch, tmp_path)
    run = _Running(tmp_path)
    try:
        t = LT.LightsTab(_Win(str(tmp_path), {}))
        t._project = str(tmp_path)
        t._shows = [CS.norm_show(BASE), CS.norm_show(dict(BASE, name="Other"))]
        monkeypatch.setattr(t, "_maker", lambda: "")
        t.set(lights=LIGHTS, songs=[{"slot": 12, "name": "Song", "seconds": 8.0, "path": "", "file": ""}])
        run.ctx.registry.service("lights", t)
        agent_link.set_enabled(run.ctx, True)
        srv = mcp.Server(link=mcp.AppLink(path=run.link))
        ask = t.ai_agent(1, "red chorus")
        assert '"Other", number 2' in ask and "red chorus" in ask and "args [1]" in ask
        assert "Ask me what" in t.ai_agent(1, " ") and t.ai_agent(9, "x") == ""
        for name in ("lights.ai_start", "lights.ai_brief", "lights.ai_apply"):
            assert name in ask and name in mcp.INSTRUCTIONS
            assert [c["name"] for c in _tool(srv, "pad_find_calls", query=name)[0]] == [name]
        said, err = _tool(srv, "pad_call", method="lights.ai_brief", args=[1, "red chorus"])
        assert not err and "red chorus" in json.dumps(said) and "chase_up" in json.dumps(said)
        said, err = _tool(srv, "pad_call", method="lights.ai_apply", args=[1, "nothing", "replace"])
        assert "problems" in json.dumps(said) and CS.norm_show(t._shows[1])["name"] == "Other"
        said, err = _tool(srv, "pad_call", method="lights.ai_apply", args=[1, GOOD, "replace"])
        assert not err
        assert CS.load(t._project)[1]["speakers"][0]["fx"] == "chase_up" and CS.load(t._project)[0] == CS.norm_show(BASE)
    finally:
        run.close()
