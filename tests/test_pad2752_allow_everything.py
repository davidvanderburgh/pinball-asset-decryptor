"""Allow everything (PAD-2752): the panel says yes for the user, for one agent, until it is turned off."""
import json
import sys

from tests.test_pad2632_agent_panel import fake, panel, until  # noqa: F401
from tests.webui_harness import web_app


def asks(p):
    return [i for i in p.s["items"] if i["k"] == "ask"]


def test_the_open_question_and_the_later_ones_are_allowed(panel, fake):  # noqa: F811
    panel.say("ask")
    card = panel.open_ask()
    assert panel.s["allow_all"] is False
    assert panel.w.call("agentpanel.allow_all", True)
    panel.wait("idle")
    assert panel.texts() == ["Allowed"] and asks(panel)[0]["id"] == card["id"]
    panel.say("ask")
    until(lambda: panel.texts() == ["Allowed"] * 2, "an answer nobody gave by hand")
    panel.wait("idle")
    assert [(i["state"], i["auto"]) for i in asks(panel)] == [("yes", True)] * 2
    if panel.kind == "acp":                             # the agent's own "Always" is not pressed for the user
        assert [i["said"] for i in asks(panel)] == ["Yes"] * 2
    panel.w.call("agentpanel.allow_all", False)
    panel.say("ask")
    assert not panel.open_ask().get("auto") and not panel.s["allow_all"]


def test_it_is_kept_for_that_agent_only(tmp_path):
    one, two = ('"%s" %s' % (sys.executable, n) for n in ("one", "two"))
    with web_app(tmp_path) as w:
        w.call("agentpanel.show", True)
        assert w.call("agentpanel.allow_all", True) is False                    # no agent, nothing to allow
        w.call("agentpanel.choose", "codex")
        w.call("agentpanel.allow_all", True)
        w.call("agentpanel.choose", "claude_code")
        assert not w.state("agentpanel")["allow_all"]
        w.call("agentpanel.choose", "other", one)
        w.call("agentpanel.allow_all", True)
        w.call("agentpanel.choose", "other", two)
        assert not w.state("agentpanel")["allow_all"]
        w.call("agentpanel.choose", "codex")
        assert w.state("agentpanel")["allow_all"]
    kept = json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8"))
    assert kept["agent_panel_allow_all"] == ["codex", "other:" + one]
    with web_app(tmp_path, settings=kept) as w:
        assert w.state("agentpanel")["allow_all"]


def test_nothing_is_allowed_after_stop(panel):  # noqa: F811
    svc = panel.w.window.service("agentpanel")
    panel.w.call("agentpanel.allow_all", True)
    panel.say("hang hard")
    until(lambda: panel.texts() == ["Thinking"], "the first words")
    panel.w.call("agentpanel.stop")
    row = {"k": "ask", "id": "x", "state": "open", "options": [{"id": "allow", "name": "Allow", "yes": True}]}
    svc._allow(row)
    assert "auto" not in row


def test_a_question_with_no_yes_waits_for_the_user(panel):  # noqa: F811
    svc = panel.w.window.service("agentpanel")
    panel.w.call("agentpanel.allow_all", True)
    panel.say("hang")
    until(lambda: panel.texts() == ["Thinking"], "the first words")
    row = {"k": "ask", "id": "x", "state": "open", "options": [{"id": "n", "name": "No", "yes": False}]}
    svc._allow(row)
    assert "auto" not in row
