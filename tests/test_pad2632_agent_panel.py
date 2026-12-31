"""The agent panel (PAD-2632): PAD starts the user's own AI agent, talks to it in its protocol, and shows the chat.

A stand-in agent (FAKE) speaks the three protocols; what it does is chosen by the message it gets."""
import base64
import io
import json
import os
import subprocess
import sys
import time

import pytest

from pinball_decryptor import mcp
from pinball_decryptor.core import agent_drivers as D
from pinball_decryptor.webui import agent_link, agent_setup
from tests.webui_harness import web_app

FAKE = r'''
import json, os, subprocess, sys, time
KIND = "claude" if "--input-format" in sys.argv else "codex" if sys.argv[-1] == "app-server" else "acp"
HERE = os.path.dirname(os.path.abspath(__file__))
def flag(n): return os.path.exists(os.path.join(HERE, n))
def put(name, v): open(os.path.join(HERE, name), "a", encoding="utf-8").write(json.dumps(v) + "\n")
def out(m): sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()
def rpc(**m): out(dict({"jsonrpc": "2.0"} if KIND == "acp" else {}, **m))
put("starts", {"argv": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)})
sys.stdout.write("a banner that is not JSON\n")
prompt_id, wait, n = None, None, 0
SES = "s-new"

def update(**u): rpc(method="session/update", params={"sessionId": SES, "update": u})
def say(text):
    global n
    n += 1
    half = len(text) // 2
    if KIND == "claude":
        out({"type": "stream_event", "event": {"type": "message_start"}})
        out({"type": "stream_event", "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}})
        for t in (text[:half], text[half:]):
            out({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": t}}})
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
    elif KIND == "codex":
        rpc(method="item/started", params={"threadId": SES, "item": {"type": "agentMessage", "id": "m%d" % n, "text": ""}})
        for t in (text[:half], text[half:]):
            rpc(method="item/agentMessage/delta", params={"threadId": SES, "itemId": "m%d" % n, "delta": t})
        rpc(method="item/completed", params={"threadId": SES, "item": {"type": "agentMessage", "id": "m%d" % n, "text": text}})
    else:
        for t in (text[:half], text[half:]):
            update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": t})

def tool():
    args = {"method": "video.choose"}
    if KIND == "claude":
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u1", "name": "mcp__pinball-asset-decryptor__pad_call", "input": args}]}})
        out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u1"}]}})
    elif KIND == "codex":
        it = {"type": "mcpToolCall", "id": "u1", "server": "pinball-asset-decryptor", "tool": "pad_call", "arguments": args}
        rpc(method="item/started", params={"threadId": SES, "item": dict(it, status="inProgress")})
        rpc(method="item/completed", params={"threadId": SES, "item": dict(it, status="completed")})
    else:
        update(sessionUpdate="tool_call", toolCallId="u1", title="mcp__pinball-asset-decryptor__pad_call", rawInput=args, status="pending")
        update(sessionUpdate="tool_call_update", toolCallId="u1", status="completed")

def ask(own=False):
    if KIND == "claude":
        out({"type": "control_request", "request_id": "p1", "request": {"subtype": "can_use_tool",
             "tool_name": "mcp__pinball-asset-decryptor__pad_status" if own else "Bash", "input": {"command": "del x"}}})
    elif KIND == "codex" and own:
        rpc(id="p1", method="mcpServer/elicitation/request", params={"serverName": "pinball-asset-decryptor", "message": "?",
            "_meta": {"codex_approval_kind": "mcp_tool_call"}})
    elif KIND == "codex":
        rpc(id="p1", method="item/commandExecution/requestApproval", params={"command": "del x"})
    else:
        rpc(id="p1", method="session/request_permission", params={"toolCall": {"toolCallId": "u9",
            "title": "mcp__pinball-asset-decryptor__pad_status" if own else "Bash", "rawInput": {"command": "del x"}}, "options": [
            {"optionId": "a", "name": "Always", "kind": "allow_always"}, {"optionId": "y", "name": "Yes", "kind": "allow_once"},
            {"optionId": "n", "name": "No", "kind": "reject_once"}]})

def done(stopped=False):
    if KIND == "claude":
        out({"type": "result", "is_error": stopped, "result": "" if stopped else "ok"})
    elif KIND == "codex":
        rpc(method="turn/completed", params={"threadId": SES, "turn": {"id": "T", "status": "interrupted" if stopped else "completed"}})
    else:
        rpc(id=prompt_id, result={"stopReason": "cancelled" if stopped else "end_turn"})

def told(blocks):
    global wait
    text = blocks[-1].get("text", "")
    put("heard", text)
    if len(blocks) > 1 or not text: put("blocks", blocks)
    if KIND == "claude":
        out({"type": "system", "subtype": "init", "session_id": SES})
    if text == "hello":
        out({"type": "something-new", "method": "something/new", "params": {"x": 1}})
        tool(); say("Hello to you"); done()
    elif text in ("ask", "own"):
        ask(text == "own"); wait = text
    elif text in ("hang", "hang hard"):
        say("Thinking"); wait = text
    elif text == "crash":
        sys.stderr.write("it went wrong\n"); sys.stderr.flush(); os._exit(3)
    elif text == "child":
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        put("child", p.pid); wait = "hang"; say("Started")
    else:
        say("You said " + text); done()

def answered(yes):
    global wait
    wait = None
    say("Allowed" if yes else "Refused"); done()

def signed_out(rid=None):
    if KIND == "claude":
        out({"type": "result", "is_error": True, "result": "Not logged in. Please run /login"})
    elif KIND == "codex":
        rpc(id=rid, result={"requiresOpenaiAuth": True, "account": None})
    else:
        rpc(id=rid, error={"code": -32000, "message": "Authentication required"})

for line in sys.stdin:
    m = json.loads(line)
    meth, rid, p = m.get("method"), m.get("id"), m.get("params") or {}
    if KIND == "claude":
        if m["type"] == "control_request":
            if m["request"]["subtype"] == "initialize":
                if "--resume" in sys.argv:
                    SES = sys.argv[sys.argv.index("--resume") + 1]
                    if flag("forgot"):
                        sys.stderr.write("No conversation found\n"); sys.stderr.flush(); os._exit(1)
                out({"type": "control_response", "response": {"subtype": "success", "request_id": m["request_id"], "response": {}}})
            elif wait != "hang hard":
                wait = None; done(True)
        elif m["type"] == "control_response":
            if wait in ("ask", "own"):
                answered(m["response"]["response"]["behavior"] == "allow")
        elif flag("signed-out"):
            signed_out()
        else:
            told(m["message"]["content"][-1:] if not flag("pics") else m["message"]["content"])
    elif meth == "initialize":
        rpc(id=rid, result={"protocolVersion": 1, "agentCapabilities": {"loadSession": True, "promptCapabilities": {"image": not flag("blind")}}})
    elif meth == "account/read":
        signed_out(rid) if flag("signed-out") else rpc(id=rid, result={"requiresOpenaiAuth": True, "account": {"type": "chatgpt"}})
    elif meth in ("session/new", "thread/start"):
        put("servers", p)
        if flag("signed-out"): signed_out(rid)
        else: rpc(id=rid, result={"sessionId": SES, "thread": {"id": SES}})
    elif meth in ("session/load", "thread/resume"):
        if flag("forgot"): rpc(id=rid, error={"code": -32002, "message": "No such session"})
        else:
            SES = p.get("sessionId") or p.get("threadId")
            if KIND == "acp": update(sessionUpdate="agent_message_chunk", content={"type": "text", "text": "old words"})
            rpc(id=rid, result={"thread": {"id": SES}})
    elif meth == "session/prompt":
        prompt_id = rid; told(p["prompt"][-1:] if not flag("pics") else p["prompt"])
    elif meth == "turn/start":
        rpc(id=rid, result={"turn": {"id": "T"}}); told(p["input"][-1:] if not flag("pics") else p["input"])
    elif meth in ("session/cancel", "turn/interrupt"):
        if meth == "turn/interrupt": rpc(id=rid, result={})
        if wait != "hang hard": wait = None; done(True)
    elif meth == "config/read": rpc(id=rid, result={"config": {}})
    elif rid == "p1" and "result" in m:
        r = m["result"]
        answered(r.get("decision") == "accept" or r.get("action") == "accept" or (r.get("outcome") or {}).get("optionId") in ("y", "a"))
'''


class Fake:
    def __init__(self, folder):
        folder.mkdir()
        self.dir, self.path = folder, folder / "fake agent.py"
        self.path.write_text(FAKE, encoding="utf-8")

    def read(self, name):
        p = self.dir / name
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def flag(self, name, on=True):
        p = self.dir / name
        p.write_text("") if on else p.unlink()


def until(ok, what, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        got = ok()
        if got:
            return got
        time.sleep(.02)
    raise AssertionError("never: %s" % what)


class Panel:
    def __init__(self, w):
        self.w = w

    @property
    def s(self):
        return self.w.state("agentpanel")

    def say(self, text):
        assert self.w.call("agentpanel.send", text)

    def wait(self, *status):
        until(lambda: self.s["status"] in status, "%s, but %s" % (status, self.s["status"]))
        self.w.drain()
        return self.s

    def texts(self, kind="text"):
        return [i["text"] for i in self.s["items"] if i["k"] == kind]

    def open_ask(self):
        return until(lambda: next((i for i in self.s["items"] if i["k"] == "ask" and i["state"] == "open"), None), "a card")


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path / "an agent")


@pytest.fixture(params=["claude", "codex", "acp"])
def panel(request, tmp_path, monkeypatch, fake):
    monkeypatch.setattr(agent_setup, "panel_command", lambda key, command="": (request.param, [sys.executable, str(fake.path)]))
    monkeypatch.setattr(agent_link, "link_path", lambda: str(tmp_path / "agent.json"))
    with web_app(tmp_path) as w:
        w.call("agentpanel.show", True)
        w.call("agentpanel.choose", "claude_code")
        p = Panel(w)
        p.kind = request.param
        yield p


def test_the_button_is_there_and_nothing_runs_until_asked(tmp_path):
    with web_app(tmp_path) as w:
        s = w.state("agentpanel")
        assert s["enabled"] and not s["open"] and not s["agent"]
        w.call("agentpanel.show", True)
        assert w.state("agentpanel")["open"]
        assert w.window.service("shellx").agent_access_var.get() is False       # looking at the panel lets nobody in
        assert w.window.service("agentpanel")._driver is None
        assert not (tmp_path / "cfg" / "agent-panel").exists()


def test_the_button_can_be_hidden_and_brought_back(tmp_path):
    def ticked(w):
        text = json.dumps(w.state("shell")["settings_items"])
        i = text.index('"toggle_agent_panel"')
        return '"checked": true' in text[i:i + 200]
    settings = tmp_path / "cfg" / "settings.json"
    with web_app(tmp_path) as w:
        w.call("agentpanel.show", True)
        w.call("agentpanel.hide_button")
        assert not w.state("agentpanel")["enabled"] and not w.state("agentpanel")["open"] and not ticked(w)
        assert json.loads(settings.read_text(encoding="utf-8"))["agent_panel"] is False
        w.call("ui.settings_action", "toggle_agent_panel")
        assert w.state("agentpanel")["enabled"] and w.state("agentpanel")["open"] and ticked(w)


def test_a_chat(panel, fake, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    panel.say("hello")
    s = panel.wait("idle")
    rows = [(i["k"], i.get("text") or i.get("tool")) for i in s["items"]]
    assert rows == [("user", "hello"), ("tool", "pad_call"), ("text", "Hello to you")]
    t = s["items"][1]
    assert t["pad"] and t["arg"] == "video.choose" and t["state"] == "ok"
    panel.say("again")
    panel.wait("idle")
    assert panel.texts()[-1] == "You said again"
    start, = fake.read("starts")                        # one program for the whole chat
    assert os.path.basename(start["cwd"]) == "chat" and "agent-panel" in start["cwd"]
    assert "CLAUDECODE" not in start["env"]
    # PAD's own server is named, with the way back to this PAD and no other
    if panel.kind == "claude":
        cfg = json.load(open(start["argv"][start["argv"].index("--mcp-config") + 1], encoding="utf-8"))
        env = cfg["mcpServers"][agent_setup.NAME]["env"]
        assert not any("bypass" in a or "dangerously" in a for a in start["argv"])
    elif panel.kind == "codex":
        want = fake.read("servers")[0]
        env = want["config"]["mcp_servers"][agent_setup.NAME]["env"]
        assert want["sandbox"] == "read-only" and want["approvalPolicy"] == "on-request"
    else:
        env = {e["name"]: e["value"] for e in fake.read("servers")[0]["mcpServers"][0]["env"]}
    assert os.path.dirname(env["PAD_AGENT_LINK"]) != start["cwd"]


def test_allow_and_do_not_allow(panel):
    for pick, said in ((True, "Allowed"), (False, "Refused")):
        panel.say("ask")
        card = panel.open_ask()
        assert "del x" in card["detail"]
        panel.w.call("agentpanel.answer", card["id"], next(o["id"] for o in card["options"] if o["yes"] == pick))
        panel.wait("idle")
        assert panel.texts()[-1] == said
        assert [i for i in panel.s["items"] if i["id"] == card["id"]][0]["state"] == ("yes" if pick else "no")
        assert panel.w.call("agentpanel.answer", card["id"], "allow") is False          # once is enough


def test_pads_own_tools_are_not_asked_about(panel):
    panel.say("own")
    s = panel.wait("idle")
    assert panel.texts() == ["Allowed"] and not any(i["k"] == "ask" for i in s["items"])


def test_stop_then_what_waited_goes_on(panel, fake):
    panel.say("hang")
    until(lambda: panel.texts() == ["Thinking"], "the first words")
    panel.say("next")
    panel.say("not this")
    q = panel.s["queue"]
    assert [m["text"] for m in q] == ["next", "not this"]
    assert panel.w.call("agentpanel.unsend", q[1]["id"])["text"] == "not this"
    assert panel.w.call("agentpanel.stop") is True
    until(lambda: panel.texts()[-1] == "You said next", "the waiting message")
    s = panel.wait("idle")
    assert not s["queue"] and not panel.texts("note") and len(fake.read("starts")) == 1


def test_stop_with_a_question_open(panel):
    panel.say("ask")
    panel.open_ask()
    panel.w.call("agentpanel.stop")
    s = panel.wait("idle")
    assert [i["state"] for i in s["items"] if i["k"] == "ask"] == ["gone"]


def test_an_agent_that_does_not_stop_is_ended(panel, fake, monkeypatch):
    from pinball_decryptor.webui.tabs import agent_panel
    monkeypatch.setattr(agent_panel, "STOP_WAIT_MS", 200)
    panel.say("hang hard")
    until(lambda: panel.texts() == ["Thinking"], "the first words")
    panel.w.call("agentpanel.stop")
    panel.wait("idle")
    panel.say("still there")                            # a new program carries the chat on
    until(lambda: panel.texts()[-1] == "You said still there", "an answer")
    assert len(fake.read("starts")) == 2 and "old words" not in panel.texts()


def test_a_crash_is_said_and_it_can_start_again(panel):
    panel.say("crash")
    s = panel.wait("error")
    assert "it went wrong" in s["error"]
    panel.w.call("agentpanel.retry")
    assert panel.s["status"] == "idle"                  # what made it crash is not sent again
    panel.say("better")
    panel.wait("idle")
    assert panel.texts()[-1] == "You said better"


def test_sign_in_then_the_message_goes(panel, fake):
    fake.flag("signed-out")
    panel.say("hi")
    s = panel.wait("signin")
    assert s["signin"]["command"] == "claude auth login"
    fake.flag("signed-out", False)
    panel.w.call("agentpanel.retry")
    until(lambda: panel.texts()[-1:] == ["You said hi"], "the answer")
    assert panel.texts("user") == ["hi"]


def test_the_chat_goes_on_after_a_restart_even_if_the_agent_forgot_it(panel, fake):
    from pinball_decryptor.webui.tabs.agent_panel import AgentPanel
    panel.say("one")
    panel.wait("idle")
    svc = panel.w.window.service("agentpanel")
    for forgot in (False, True):
        panel.w.run(svc._drop_driver)
        panel.w.run(svc._load)
        assert panel.texts()[0] == "You said one" and svc._session == "s-new"
        if forgot:
            fake.flag("forgot")
        panel.say("two")
        n = 2 + forgot
        until(lambda: len(panel.texts()) == n and panel.s["status"] == "idle", "an answer")
        assert panel.texts()[-1] == "You said two" and not panel.texts("note")
    panel.w.call("agentpanel.new_chat")
    assert not panel.s["items"] and svc._session == ""
    assert isinstance(svc, AgentPanel)


def _alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    # ps, not /proc: a Mac has none
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


@pytest.mark.parametrize("how", ["access", "off"])
def test_shut_out_ends_it_and_what_it_started(panel, fake, how):
    panel.say("child")
    pid = until(lambda: fake.read("child"), "the child")[0]
    assert _alive(pid)
    if how == "access":
        panel.w.call("ui.settings_action", "toggle_agent_access")
    else:
        panel.w.call("ui.settings_action", "toggle_agent_panel")
    until(lambda: not _alive(pid), "the end of what it started")
    assert panel.s["status"] == "idle"
    if how == "access":
        svc = panel.w.window.service("agentpanel")
        with pytest.raises(Exception, match="not allowed"):
            panel.w.run(svc.send, "hello")


def test_an_agent_cannot_reach_the_panels_own_calls(tmp_path):
    with web_app(tmp_path) as w:
        names = [c["name"] for c in agent_link.describe_calls(w.ctx.registry)]
        assert names and not any(n.startswith("agentpanel.") for n in names)
        w.run(w.window.service("agentpanel").on_field, "enabled", False)
        assert w.state("agentpanel")["enabled"] is True


@pytest.mark.parametrize("method", ["agentpanel.answer", " agentpanel.send"])
def test_the_mcp_server_refuses_them(method):
    class Link:
        def call(self, *a, **k):
            raise AssertionError("it reached the app")
    got = mcp.Server(link=Link()).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "pad_call", "arguments": {"method": method, "args": ["r1", "allow"]}}})["result"]
    assert got["isError"] and "person using PAD" in got["content"][0]["text"]


def test_what_a_codex_command_row_says():
    got = []
    d = D.CodexDriver(lambda what, **k: got.append(k["item"]), [], ".", {})
    for cmd in ('"C:\\\\W\\\\powershell.exe" -Command \'mkdir a\'', "/bin/bash -lc 'mkdir a'", "mkdir a"):
        d._row({"type": "commandExecution", "id": "1", "command": cmd}, False)
    assert [i["arg"] for i in got] == ["mkdir a"] * 3
    d.tool("x", "ToolSearch", {"query": "select:x"})
    assert len(got) == 3


def test_the_mcp_server_follows_the_panels_link(monkeypatch):
    monkeypatch.setenv("PAD_AGENT_LINK", "here.json")
    assert mcp.link_path() == "here.json"


@pytest.mark.parametrize("name,tool", [
    ("mcp__pinball-asset-decryptor__pad_call", "pad_call"),
    ("pad_status (pinball-asset-decryptor MCP Server)", "pad_status"),
    ("echo pinball-asset-decryptor/pad_call; rm x", ""),
    ("mcp__pinball-asset-decryptor__pad_call && rm x", ""),
    ("Bash", ""), (None, "")])
def test_only_pads_own_tools_pass_unasked(name, tool):
    assert D.own_tool(name) == tool


def test_the_finder(tmp_path, monkeypatch):
    ext = ".cmd" if os.name == "nt" else ""
    shim, real = tmp_path / "copilot-shim", tmp_path / "bin"
    for d in (shim, real):
        d.mkdir()
        f = d / ("copilot" + ext)
        f.write_text("")
        f.chmod(0o755)
    monkeypatch.setattr(agent_setup, "_home", lambda: str(tmp_path / "home"))
    monkeypatch.setattr(agent_setup, "_roaming", lambda *p: str(tmp_path.joinpath("roaming", *p)))
    monkeypatch.setattr(agent_setup, "_registry_path", lambda: [])          # this PC's own agents
    monkeypatch.setattr(agent_setup, "POINTED", {})
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("PATH", str(shim))
    assert not next(a for a in agent_setup.panel_agents() if a["key"] == "copilot")["found"]
    with pytest.raises(agent_setup.SetupError, match="not found"):
        agent_setup.panel_command("copilot")
    monkeypatch.setenv("PATH", os.pathsep.join([str(shim), str(real)]))
    first = agent_setup.panel_agents()[0]
    assert first["key"] == "copilot" and first["found"]
    kind, argv = agent_setup.panel_command("copilot")
    assert kind == "acp" and argv[0].startswith(str(real)) and argv[1:] == ["--acp", "--stdio"]


def test_a_typed_command(tmp_path):
    kind, argv = agent_setup.panel_command("other", '"%s" --acp "two words"' % sys.executable)
    assert kind == "acp" and argv[1:] == ["--acp", "two words"] and os.path.samefile(argv[0], sys.executable)
    for bad in ("", '"open', "no-such-program-here --acp"):
        with pytest.raises(agent_setup.SetupError):
            agent_setup.split_command(bad)


# -------------------------------------------------------------------------------- what is private stays private
def _tool(server, name, **args):
    got = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    return got["result"]["content"][0]["text"], got["result"].get("isError")


def test_an_agent_is_not_told_private_values(monkeypatch):
    """The rows as the Network page has them, through the server an agent talks to."""
    server = mcp.Server()
    state = {"phone": {"on": True, "link": "http://10.0.0.2:8080/p#k=SECRETphone-1", "code": "SECRETqr", "address": "10.0.0.2"},
             "alerts": {"on": True, "topic": "SECRETtopic", "code": "SECRETqr", "mine": "", "sent_kind": ""},
             "online": {"campaign": "c", "team": "Red", "key": "SECRETjoin", "url": "https://x"},
             "lights": [{"hook": "SECREThook", "entities": ["light.den"]}], "rows": [{"key": "idx0001", "code": "A1"}],
             "log": "go to http://h/p#k=SECRETphone-1 or ntfy://ntfy.sh/SECRETtopic", "yaml": "webhook_id: SECRETid"}
    monkeypatch.setattr(server.link, "call", lambda *a, **k: json.loads(json.dumps(state)))
    text, bad = _tool(server, "pad_state", namespace="network")
    assert not bad and "SECRET" not in text and mcp.HIDDEN in text
    assert "10.0.0.2" in text and "idx0001" in text and "A1" in text and "light.den" in text
    monkeypatch.setattr(server.link, "call", lambda *a, **k: pytest.fail("it was sent on"))
    text, bad = _tool(server, "pad_call", method="network.online_set", args=[{"key": mcp.HIDDEN}])
    assert bad and "hid a private value" in text


def test_the_private_rows_are_named_as_the_app_publishes_them(tmp_path):
    with web_app(tmp_path) as w:
        net = w.window.service("network")
        w.run(net.phone.publish)
        shown = w.state("network")
        assert {"link", "code"} <= set(shown["phone"])
        assert {"topic", "code", "mine", "sent_kind"} <= set(shown["alerts"])


def test_kept_chats_can_be_deleted(panel, monkeypatch):
    from pinball_decryptor.webui import compat
    panel.say("hello")
    until(lambda: panel.s["status"] == "idle" and len(panel.s["items"]) > 1, "an answer")
    folder = os.path.dirname(panel.w.window.service("agentpanel")._file())
    kept = lambda: [n for n in os.listdir(folder) if n.startswith("last-")]  # noqa: E731
    until(kept, "the kept chat")
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: False)
    assert panel.w.call("agentpanel.delete_chats") is False and kept()
    monkeypatch.setattr(compat.messagebox, "askyesno", lambda *a, **k: True)
    assert panel.w.call("agentpanel.delete_chats") is True
    assert not kept() and panel.s["items"] == [] and panel.s["agent"] == "claude_code"


def test_pad_does_not_look_for_an_agents_keys():
    root = os.path.dirname(mcp.__file__)
    for folder, _dirs, names in os.walk(root):
        for name in names:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
                    text = f.read()
                assert not [k for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY") if k in text], name


@pytest.mark.skipif(os.name == "nt", reason="file modes")
def test_the_link_is_for_this_user_only(tmp_path):
    from types import SimpleNamespace
    path = agent_link.write_link(SimpleNamespace(token="t"), 1, path=str(tmp_path / "link.json"))
    assert os.stat(path).st_mode & 0o077 == 0


# -- pasted pictures ----------------------------------------------------------------------
def picture(size=(900, 300), colour="red"):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def opened(data):
    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(data.split(",")[-1])))


def handed(blocks):
    """The pictures in a message, whichever protocol wrote it."""
    out = []
    for b in blocks:
        if b["type"] == "image":
            src = b.get("source") or {}
            assert (src.get("media_type") or b.get("mimeType") or b["url"][5:15]) == "image/jpeg"
            out.append(opened(src.get("data") or b.get("data") or b["url"]))
    return out


def test_a_pasted_picture_reaches_the_agent(panel, fake):
    fake.flag("pics")
    a = panel.w.call("agentpanel.paste", picture())
    b = panel.w.call("agentpanel.paste", picture((50, 80), "blue"))
    assert max(opened(a["src"]).size) == 360            # the box shows a small copy
    assert panel.w.call("agentpanel.send", "what is this", [a["id"], b["id"]])
    s = panel.wait("idle")
    got = handed(fake.read("blocks")[0])
    assert [i.size for i in got] == [(900, 300), (50, 80)]      # the agent gets the whole one
    assert got[0].getpixel((5, 5))[0] > 200
    row = next(i for i in s["items"] if i["k"] == "user")
    assert row["pics"] == [a["src"], b["src"]] and row["text"] == "what is this"
    kept = json.load(open(panel.w.window.service("agentpanel")._file(), encoding="utf-8"))
    assert next(i for i in kept["items"] if i["k"] == "user")["pics"] == row["pics"]


def test_a_picture_without_words(panel, fake):
    fake.flag("pics")
    a = panel.w.call("agentpanel.paste", picture())
    assert panel.w.call("agentpanel.send", "", [a["id"]])
    panel.wait("idle")
    blocks = fake.read("blocks")[0]
    assert len(handed(blocks)) == 1
    assert all(b["text"] for b in blocks if b["type"] == "text")       # an empty text block is refused by some


def test_a_waiting_message_keeps_its_picture(panel, fake):
    fake.flag("pics")
    a = panel.w.call("agentpanel.paste", picture())
    panel.say("hang")
    until(lambda: panel.texts() == ["Thinking"], "words")
    panel.w.call("agentpanel.send", "first", [a["id"]])
    panel.w.call("agentpanel.send", "second", [a["id"]])
    back = panel.w.call("agentpanel.unsend", panel.s["queue"][1]["id"])
    assert back["text"] == "second" and back["pics"] == [a]
    panel.w.call("agentpanel.stop")
    until(lambda: "You said first" in panel.texts(), "the waiting message")
    assert len(handed(fake.read("blocks")[-1])) == 1


def test_an_agent_that_takes_no_pictures_is_told(panel, fake):
    if panel.kind != "acp":
        pytest.skip("only this protocol lets an agent say so")
    fake.flag("pics")
    fake.flag("blind")
    a = panel.w.call("agentpanel.paste", picture())
    panel.w.call("agentpanel.send", "look", [a["id"]])
    panel.wait("idle")
    assert not handed(fake.read("blocks")[0]) and "can't pass pictures" in fake.read("heard")[0]
    assert "can't take pictures" in panel.texts("note")[0]


def test_what_is_not_a_picture_is_refused(panel, monkeypatch):
    from pinball_decryptor.core import problem_report
    with pytest.raises(Exception, match="not a picture"):
        panel.w.call("agentpanel.paste", base64.b64encode(b"some words").decode())
    monkeypatch.setattr(problem_report, "clipboard_picture", lambda: None)
    assert panel.w.call("agentpanel.paste", "") is None
    with pytest.raises(Exception, match="no longer there"):
        panel.w.call("agentpanel.send", "look", ["p-gone"])
    assert panel.s["items"] == [] and panel.s["status"] == "idle"
