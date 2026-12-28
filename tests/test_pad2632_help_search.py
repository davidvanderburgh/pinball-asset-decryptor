"""PAD-2632: the help search (Tips window, Find anything, an agent's pad_help), asking the agent from elsewhere in the
app, and the post for Discord."""

import sys

import pytest

from pinball_decryptor import mcp
from pinball_decryptor.core import discord_post, help_search
from pinball_decryptor.webui import agent_link, agent_setup
from tests.test_installer import INSTALLER, ISS
from tests.test_pad2632_agent_panel import fake, until          # noqa: F401
from tests.webui_harness import web_app


def keys(query, sections=None, limit=4):
    return [s["key"] for s in help_search.search(sections or help_search.guide_sections(), query, limit)]


@pytest.mark.parametrize("query, section", [
    ("Ubuntu failed to install", "guide:common-problems.md#installing-and-starting"),
    ("how do I put two games on one card?", "guide:multi-boot.md#two-code-versions-on-one-card"),
    ("undo a change", "guide:using-the-app.md#undo-and-redo"),
    ("move my mods to a new version", "guide:using-the-app.md#transfer-mods-to-new-version"),
    ("is my password safe with an agent", "guide:ai-agents.md#your-account-and-your-passwords"),
])
def test_a_question_finds_its_section(query, section):
    assert section in keys(query)


@pytest.mark.parametrize("query", ["weather in paris", "bake a chocolate cake", "", "   ", "?!", "the"])
def test_what_the_help_does_not_cover_finds_nothing_much(query):
    assert len(keys(query)) <= (4 if query == "the" else 0)


def test_the_word_being_typed_counts():
    assert keys("extr")
    assert keys("extr ") == []


def test_a_page_is_split_by_its_headings():
    got = help_search.split_page("x.md", "# Page\n[← Back](y)\nTop\n## One\nA ![pic](p.png)b\n```\n# not a heading\n```\n"
                                 "## One\nC\n## Empty\n")
    assert [(s["key"], s["place"]) for s in got] == [
        ("guide:x.md#page", "Page"), ("guide:x.md#one", "Page"), ("guide:x.md#one-1", "Page")]
    assert got[0]["text"] == "Top" and "p.png" not in got[1]["text"] and "# not a heading" in got[1]["text"]


def test_a_long_section_is_cut_to_what_was_asked():
    text = "\n".join("| row %d | %s |" % (i, "the ubuntu one" if i == 70 else "something else") for i in range(200))
    got = help_search.excerpt(text, "ubuntu", 400)
    assert "row 70 " in got and len(got) < 460
    assert help_search.excerpt("short", "x") == "short"


def test_every_build_ships_the_guide():
    assert r'Source: "{#ProjectDir}\docs\guide\*.md"; DestDir: "{app}\docs\guide"' in ISS.read_text(encoding="utf-8")
    for name in ("build_linux.sh", "build_macos.sh"):
        assert '--add-data "$ROOT_DIR/docs/guide:docs/guide"' in (INSTALLER / name).read_text(encoding="utf-8")


def test_the_help_in_the_app(tmp_path):
    with web_app(tmp_path) as w:
        hits = w.call("shellx.help_search", "ubuntu failed to install")
        assert any(h["kind"] == "guide" for h in hits) and all(h["title"] and h["text"] for h in hits)
        page = w.call("shellx.help_read", "guide:common-problems.md#installing-and-starting")
        assert page["blocks"] and page["url"].endswith("docs/guide/common-problems.md#installing-and-starting")
        assert w.call("shellx.help_read", "guide:../../secrets.md#x") is None
        assert w.call("shellx.help_search", "bake a chocolate cake") == []


def test_an_agent_gets_the_same_help():
    asked = []

    class Link:
        def call(self, method, args=(), **_kw):
            asked.append((method, args))
            return {"covered": False}
    mcp.Server(link=Link()).tool("pad_help", {"query": "replace a song"})
    assert asked == [("agent.help", ["replace a song", 5])]


def test_what_an_agent_is_told(tmp_path):
    with web_app(tmp_path) as w:
        sx = w.window.service("shellx")
        got = sx.help_for_agent("ubuntu failed to install")
        assert got["covered"] and all(r["where"] and r["text"] for r in got["results"])
        assert any("Common problems" in r["where"] for r in got["results"])
        assert sx.help_for_agent("bake a chocolate cake")["covered"] is False


@pytest.fixture
def app(tmp_path, monkeypatch, fake):                                          # noqa: F811
    monkeypatch.setattr(agent_setup, "panel_command", lambda key, command="": ("claude", [sys.executable, str(fake.path)]))
    monkeypatch.setattr(agent_link, "link_path", lambda: str(tmp_path / "agent.json"))
    with web_app(tmp_path) as w:
        yield w


def test_a_question_waits_until_an_agent_is_picked(app):
    app.call("agentpanel.ask", "why?")
    s = app.state("agentpanel")
    assert s["open"] and s["kept"] == "why?" and not s["items"]
    assert app.window.service("shellx").agent_access_var.get() is False        # asking lets nobody in by itself
    app.call("agentpanel.choose", "claude_code")
    until(lambda: any(r["k"] == "user" and r["text"] == "why?" for r in app.state("agentpanel")["items"]), "the question")
    assert app.state("agentpanel")["kept"] == ""


def test_a_kept_question_can_be_dropped(app):
    app.call("agentpanel.ask", "why?")
    app.call("agentpanel.drop_kept")
    app.call("agentpanel.choose", "claude_code")
    assert not app.state("agentpanel")["items"]


def test_a_hidden_panel_is_not_opened_by_a_question(app):
    app.call("agentpanel.hide_button")
    assert app.call("agentpanel.ask", "why?") is False
    assert not app.state("agentpanel")["open"] and not app.state("agentpanel")["kept"]


def test_the_post_for_discord_from_a_chat(app):
    assert app.call("agentpanel.discord_post") == ""
    app.call("agentpanel.choose", "claude_code")
    app.call("agentpanel.ask", "Why is my build broken?")
    until(lambda: app.state("agentpanel")["status"] == "idle", "the answer")
    app.window.append_log("Could not write the card", "error")
    post = app.call("agentpanel.discord_post")
    assert "**Question:** Why is my build broken?" in post and "PAD: v" in post and "**The AI agent said:**" in post


def test_the_post_leaves_private_things_out():
    post = discord_post.build(
        "Why does C:\\Users\\Jane\\My Mods\\godzilla fail? @everyone", [("PAD", "v9"), ("Card", "godzilla.raw"), ("Tab", "")],
        "No file /home/jane/x.wav at https://pad.example/#k=abcdef123", ["video.choose"] * 2, "jane should look " * 200,
        paths=["C:\\Users\\Jane\\My Mods\\godzilla"], user="jane")
    assert "jane" not in post.lower() and "My Mods" not in post and "abcdef123" not in post
    assert "@everyone" not in post and "Tab" not in post
    assert "PAD: v9, Card: godzilla.raw" in post and len(post) <= discord_post.MAX_POST


def test_an_error_that_is_in_the_question_is_not_repeated():
    post = discord_post.build("PAD said: disk full", error="disk full")
    assert post.count("disk full") == 1


def test_a_result_shows_the_line_that_answers():
    text = "| What | Do |\n|---|---|\n| Other | Nothing here to see |\n| Ubuntu **failed** | Press [Restart](x.md) `now` |"
    assert help_search.snippet(text, "ubuntu failed") == "Ubuntu failed: Press Restart now"
    assert help_search.snippet("word " * 100, "word").endswith("…")
