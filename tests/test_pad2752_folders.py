"""Folders the panel's agents may work in without asking (PAD-2752): inside them no question, everywhere else as before."""
import json
import os

import pytest

from pinball_decryptor import mcp
from pinball_decryptor.core import agent_drivers as D
from pinball_decryptor.webui.rpc import RpcError
from pinball_decryptor.webui.tabs import agent_panel as A
from tests.test_pad2632_agent_panel import fake, panel, until  # noqa: F401
from tests.webui_harness import web_app


@pytest.fixture
def mods(tmp_path):
    d = tmp_path / "My Mods (1), new"
    d.mkdir()
    (tmp_path / "My Mods (1), new 2").mkdir()
    return d


def link(src, dst):
    try:
        os.symlink(str(dst), str(src), target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(dst), str(src))


def test_inside(mods, tmp_path):
    ok = [str(mods)]
    assert D.inside(str(mods / "a.wav"), ok) and D.inside(str(mods / "new" / "b.wav"), ok) and D.inside(str(mods), ok)
    assert not D.inside(str(tmp_path / "My Mods (1), new 2" / "a.wav"), ok)     # a name that only begins the same
    assert not D.inside(str(mods / ".." / "a.wav"), ok)
    assert not D.inside("a.wav", ok) and not D.inside("", ok) and not D.inside(None, ok) and not D.inside(str(mods / "a"), [])
    assert not D.inside(str(mods / ".git" / "hooks" / "x"), ok) and not D.inside(str(mods / ".envrc"), ok)
    link(mods / "way out", tmp_path)
    assert not D.inside(str(mods / "way out" / "a.wav"), ok)
    if os.name == "nt":
        assert D.inside(str(mods / "a.wav").upper(), ok)


def driver(cls, folders):
    said, sent = [], []
    d = cls(lambda what, **data: said.append((what, data)), ["x"], "cwd", {"command": "pad", "args": []}, folders=folders)
    d.child = type("C", (), {"send": staticmethod(sent.append)})
    return d, said, sent


def test_claude_asks_only_outside(mods, tmp_path):
    d, said, sent = driver(D.ClaudeDriver, [str(mods)])

    def asks(tool, **args):
        del said[:], sent[:]
        d.on_message({"type": "control_request", "request_id": "p", "request": {"subtype": "can_use_tool", "tool_name": tool, "input": args}})
        item = said[0][1]["item"]
        assert (item["state"] == "open") == (not sent)
        assert not sent or (sent[0]["response"]["response"]["behavior"] == "allow" and item["auto"])
        return not sent
    f, out = str(mods / "a.txt"), str(tmp_path / "a.txt")
    assert not asks("Write", file_path=f, content="x") and not asks("Edit", file_path=f) and not asks("Read", file_path=f)
    assert asks("Write", file_path=out) and asks("Read", file_path=out) and asks("Write") and asks("Grep", pattern="x")
    assert asks("Bash", command="cp %s %s" % (f, f), file_path=f)               # a command is never judged by its words
    assert asks("mcp__other__write", file_path=f)


def test_acp_asks_only_outside(mods, tmp_path):
    d, said, sent = driver(D.AcpDriver, [str(mods)])
    d._tools = {}
    opts = [{"optionId": "a", "name": "Always", "kind": "allow_always"}, {"optionId": "y", "name": "Yes", "kind": "allow_once"},
            {"optionId": "n", "name": "No", "kind": "reject_once"}]

    def asks(options=opts, **call):
        del said[:], sent[:]
        d.on_request("p", "session/request_permission", {"toolCall": dict(call, toolCallId="t", title="Step"), "options": options})
        assert not sent or sent[0]["result"]["outcome"]["optionId"] == "y"      # never the agent's own "always"
        return not sent
    f, out = {"path": str(mods / "a.txt")}, {"path": str(tmp_path / "a.txt")}
    assert not asks(kind="edit", locations=[f]) and not asks(kind="read", locations=[f])
    assert asks(kind="edit", locations=[f, out]) and asks(kind="edit", locations=[]) and asks(kind="edit") and asks(locations=[f])
    assert asks(kind="execute", locations=[f]) and asks(kind="move", locations=[f]) and asks(kind="edit", locations=[f, {"line": 1}])
    assert asks(kind="edit", locations=[f], content=[{"type": "diff", "path": out["path"], "newText": ""}])
    assert asks(options=opts[:1] + opts[2:], kind="edit", locations=[f])
    d._tool_call({"toolCallId": "t", "title": "Step", "kind": "edit", "locations": [f]})    # said before the question
    assert not asks()


@pytest.mark.parametrize("own", [None, "elevated"])
def test_codex_is_started_with_the_folders(mods, monkeypatch, own):
    def want(folders):
        d, said, sent = driver(D.CodexDriver, folders)
        d._waiting, d._rid = {}, 0
        d._account({}, None)
        if sent[-1]["method"] == "config/read":
            d.on_message({"id": sent[-1]["id"], "result": {"config": {"windows": {"sandbox": own}} if own else {}}})
        assert sent[-1]["method"] == "thread/start"
        return d, said, sent[-1]
    d, said, m = want(())
    assert m["params"]["sandbox"] == "read-only" and list(m["params"]["config"]) == ["mcp_servers"]      # as it always was
    d, said, m = want((str(mods),))
    box = m["params"]["config"]["sandbox_workspace_write"]
    assert m["params"]["sandbox"] == "workspace-write" and box["writable_roots"] == [str(mods)] and box["network_access"] is False
    assert m["params"]["config"].get("windows") == ({"sandbox": "unelevated"} if os.name == "nt" and not own else None)
    d.on_message({"id": m["id"], "result": {"thread": {"id": "s"}, "sandbox": {"type": "readOnly"}}})
    assert ("folders", {"ok": False}) in said


def test_folders_that_cannot_be_one(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for d in (home / "Music", home / ".codex" / "x", tmp_path / "cfg" / "agent-panel"):
        d.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(A.config, "SETTINGS_FILE", str(tmp_path / "cfg" / "settings.json"))
    assert A.work_folder('"%s"' % (home / "Music")) == os.path.realpath(home / "Music")
    system = os.environ["SystemRoot"] if os.name == "nt" else "/etc"
    for bad in (home, tmp_path, os.path.abspath(os.sep), system, home / ".codex" / "x", tmp_path / "cfg", tmp_path / "cfg" / "agent-panel",
                os.path.dirname(A.__file__), home / "not there", "Music", ""):
        with pytest.raises(RpcError):
            A.work_folder(str(bad))


def test_the_folder_a_question_is_about(mods):
    f = str(mods / "sub" / "a.wav")
    assert A.folder_named("\"C:\\Windows\\System32\\powershell.exe\" -Command \"Copy-Item '%s' x\"" % f) == os.path.realpath(mods)
    assert A.folder_named("file_path: %s\ncontent: hi" % f) == os.path.realpath(mods)
    assert A.folder_named("file_path: x\nls -la") == ""


def test_they_are_kept_and_no_agent_can_add_one(mods, tmp_path):
    (mods / "sub").mkdir()
    with web_app(tmp_path) as w:
        assert w.state("agentpanel")["folders"] == []
        w.call("agentpanel.add_folder", str(mods / "sub"))
        w.call("agentpanel.add_folder", str(mods))                              # takes the one inside it along
        w.call("agentpanel.add_folder", str(mods / "sub"))
        assert w.state("agentpanel")["folders"] == [os.path.realpath(mods)]
    kept = json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8"))
    with web_app(tmp_path, settings=kept) as w:
        svc = w.window.service("agentpanel")
        assert svc._folders_now() == [os.path.realpath(mods)]
        w.call("agentpanel.remove_folder", os.path.realpath(mods))
        assert w.state("agentpanel")["folders"] == []
    assert "agentpanel." in open(mcp.__file__, encoding="utf-8").read()         # the refusal itself: test_pad2632


def test_a_change_while_it_works(panel, fake, mods):  # noqa: F811
    panel.say("ask")
    card = panel.open_ask()
    panel.w.call("agentpanel.add_folder", str(mods))
    if panel.kind != "codex":                           # counts at once; the open question is about a command, so it stays
        assert panel.open_ask()["id"] == card["id"] and len(fake.read("starts")) == 1
        assert panel.w.window.service("agentpanel")._driver.folders == [os.path.realpath(mods)]
        return
    until(lambda: len(fake.read("starts")) == 2, "a new start")
    until(lambda: fake.read("heard")[-1].startswith("The folders you can work in"), "going on")
    panel.wait("idle")
    assert os.path.realpath(mods) in fake.read("heard")[-1]
    panel.say("ask")
    panel.open_ask()
    panel.w.call("agentpanel.remove_folder", os.path.realpath(mods))
    until(lambda: fake.read("heard")[-1].startswith("There are no folders"), "going on without")
    panel.wait("idle")
    panel.w.call("agentpanel.add_folder", str(mods))    # idle: nothing is said, the next message starts it again
    n = len(fake.read("heard"))
    assert panel.s["status"] == "idle" and panel.w.window.service("agentpanel")._driver is None
    panel.say("hi")
    until(lambda: len(fake.read("heard")) == n + 1, "the message")


def test_an_open_question_about_the_folder_is_answered(panel, mods, monkeypatch):  # noqa: F811
    if panel.kind == "codex":
        pytest.skip("Codex starts again")
    panel.say("ask")
    panel.open_ask()
    monkeypatch.setattr(type(panel.w.window.service("agentpanel")._driver), "in_folders",
                        lambda self, ask: "y" if panel.kind == "acp" else "allow")
    panel.w.call("agentpanel.add_folder", str(mods))
    panel.wait("idle")
    assert panel.texts() == ["Allowed"] and [i["auto"] for i in panel.s["items"] if i["k"] == "ask"] == [True]
