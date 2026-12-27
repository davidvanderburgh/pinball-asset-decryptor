"""PAD-2566: the Network tab's box for your own public keys takes a key whatever the project's card is.  It was greyed
for a project worked straight from the SD card in the reader, though Let them in now needs only the machine.  The
box in js/tabs/network.js, in a real browser on a bare page, and the notes webui/tabs/network.py gives it."""

import json
import mimetypes
import os
import re

import pytest

from pinball_decryptor.core import card_extras
from tests.test_card_extras import key
from tests.test_pad2442_column_widths import WEBUI, browser  # noqa: F401 - the shared browser fixture
from tests.webui_harness import web_app

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body><div id="app"></div>
<script type="module">
import { html, render } from "/static/js/core/ui.js";
import { ProjectRemote } from "/static/js/tabs/network.js";
window.calls = [];
const real = window.fetch;
window.fetch = (u, o) => { if (o && o.body) { try { const b = JSON.parse(o.body); if (b.m) calls.push([b.m, ...b.a]); } catch {} }
  return Promise.resolve(new Response(JSON.stringify({ ok: true, r: true }), { headers: { "Content-Type": "application/json" } })); };
window.n = { project: "P", source: "", supported: false, reason: "why not", enabled: false, public_keys: "",
             address: "192.168.1.50", running: false, maker: "stern", others: [] };
window.show = (over) => { Object.assign(n, over); render(html`<${ProjectRemote} n=${{ ...n }} />`, document.getElementById("app")); };
show({});
window.ready_ = true;
</script>"""


def _serve(route):
    path = re.sub(r"^https?://[^/]+/", "", route.request.url).split("?")[0]
    if not path:
        return route.fulfill(body=PAGE, content_type="text/html; charset=utf-8")
    full = os.path.join(WEBUI, *path.split("/"))
    if not os.path.isfile(full):
        return route.fulfill(status=404, body="")
    kind = "text/javascript" if full.endswith(".js") else mimetypes.guess_type(full)[0]
    return route.fulfill(path=full, content_type=kind or "application/octet-stream")


@pytest.fixture
def page(browser):  # noqa: F811
    page = browser.new_page(viewport={"width": 900, "height": 1200})
    page.set_default_timeout(8000)
    page.route("**/*", _serve)
    page.goto("http://pad.test/")
    page.wait_for_function("window.ready_ === true")
    yield page
    page.close()


def _open(page, **over):
    page.evaluate("(o) => show(o)", over)
    page.get_by_text("Advanced: let another computer").click()
    return page.locator("#net-ssh-public-keys")


def _saves(page):
    return [c for c in page.evaluate("calls") if c[0] == "network.configure"]


@pytest.mark.parametrize("project", ["P", ""])
def test_a_key_goes_in_and_to_the_machine_with_no_card_image(page, project):
    box = _open(page, project=project)
    assert box.is_enabled()
    box.fill("ssh-ed25519 AAAA me")
    page.wait_for_timeout(500)
    assert "not saved with a project" in page.locator("#app").inner_text()
    page.get_by_text("Let them in now", exact=True).last.click()
    assert ["network.keys_on_machine", "ssh-ed25519 AAAA me"] in page.evaluate("calls")
    assert _saves(page) == []                       # a saved choice would refuse every write straight to the card


def test_a_typed_key_outlives_a_card_pick_and_is_saved_when_asked(page):
    box = _open(page)
    box.fill("ssh-ed25519 AAAA me")
    page.evaluate("show({ source: 'card.raw', supported: true, enabled: true })")
    page.wait_for_timeout(500)
    assert box.input_value() == "ssh-ed25519 AAAA me" and _saves(page) == []
    page.get_by_text("Save with this project", exact=True).click()
    assert _saves(page) == [["network.configure", True, "ssh-ed25519 AAAA me", "P"]]    # the card's own On is kept
    page.evaluate("show({ project: 'Q', enabled: false })")
    page.wait_for_timeout(100)
    assert box.input_value() == ""                  # another project's box is its own


def test_a_supported_project_still_saves_as_you_type(page):
    box = _open(page, source="card.raw", supported=True)
    box.fill("ssh-ed25519 AAAA me")
    page.wait_for_timeout(600)
    assert _saves(page) == [["network.configure", False, "ssh-ed25519 AAAA me", "P"]]
    # while a job runs the box still takes text, and it is saved once the job ends
    page.evaluate("show({ running: true })")
    box.fill("ssh-ed25519 BBBB me")
    page.wait_for_timeout(500)
    assert len(_saves(page)) == 1
    page.evaluate("show({ running: false })")
    page.wait_for_timeout(500)
    assert _saves(page)[-1][2] == "ssh-ed25519 BBBB me"


@pytest.mark.parametrize("mfr,says", [("stern", "press Set up remote access on this card"),
                                      ("jjp", "Pick the game's install file"),
                                      ("cgc", "Pick a card image file")])
def test_a_project_on_the_card_in_the_reader_says_why_in_plain_words(tmp_path, monkeypatch, mfr, says):
    from pinball_decryptor.core import rawdevice
    monkeypatch.setattr(rawdevice, "is_device_path", lambda p: p == "/dev/disk4")
    with web_app(tmp_path, mfr=mfr) as w:
        project = tmp_path / "project"
        project.mkdir()
        w.run(w.window.write_assets_var.set, str(project))
        w.run(w.window.write_upd_var.set, "/dev/disk4")
        w.run(w.window.service("network").on_show)
        st = w.state("network")
        assert not st["supported"] and says in st["reason"], json.dumps(st["reason"])
        assert w.call("network.configure", True, key(), str(project)) is False
        assert card_extras.load(str(project)) is None
