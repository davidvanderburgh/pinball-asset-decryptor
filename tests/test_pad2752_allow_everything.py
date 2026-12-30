"""Always allow everything (PAD-2752): the panel says yes for the user, whichever agent it is, until it is turned off."""
import json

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


def test_it_covers_every_agent_and_is_kept(tmp_path):
    with web_app(tmp_path) as w:
        assert not w.state("agentpanel")["allow_all"]                           # off by default
        w.call("agentpanel.allow_all", True)                                    # before any agent is picked
        for key in ("codex", "claude_code"):
            w.call("agentpanel.choose", key)
            assert w.state("agentpanel")["allow_all"]
    kept = json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8"))
    assert kept["agent_panel_allow_all"] is True
    with web_app(tmp_path, settings=kept) as w:
        assert w.state("agentpanel")["allow_all"]


def test_the_menu_item_turns_it_off_but_never_on(tmp_path):
    """An agent can press menu items; only the page's dialog, by a call agents are refused, turns it on."""
    def ticked(w):
        text = json.dumps(w.state("shell")["settings_items"])
        return '"checked": true' in text[text.index('"toggle_agent_allow_all"'):][:200]
    with web_app(tmp_path) as w:
        w.call("ui.settings_action", "toggle_agent_allow_all")
        assert not w.state("agentpanel")["allow_all"] and not ticked(w)
        w.call("agentpanel.allow_all", True)
        assert ticked(w)
        w.call("ui.settings_action", "toggle_agent_allow_all")
        assert not w.state("agentpanel")["allow_all"] and not ticked(w)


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
