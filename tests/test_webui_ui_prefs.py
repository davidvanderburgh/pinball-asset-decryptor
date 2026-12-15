"""PAD-2114: what the page keeps in localStorage (the My machines hint's Got
it, the log height, pane widths) outlives a restart, though every launch
serves the page on a new port (a new origin, so an empty localStorage)."""

import json
import urllib.error
import urllib.request

import pytest


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    from pinball_decryptor.core import config
    from pinball_decryptor.webui import ui_prefs
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    return ui_prefs


def test_saved_keys_round_trip_and_only_pad_keys(prefs):
    assert prefs.load() == {}
    assert prefs.apply({"set": {"pad.hint.mymachines": "1", "pad.log.h": "200",
                                "other": "x", "pad.bad": 5}})
    assert prefs.load() == {"pad.hint.mymachines": "1", "pad.log.h": "200"}
    assert prefs.apply({"del": ["pad.log.h"]})
    assert prefs.load() == {"pad.hint.mymachines": "1"}
    assert not prefs.apply("junk")


def test_broken_file_reads_as_empty(prefs):
    with open(prefs.path(), "w", encoding="utf-8") as f:
        f.write("{not json")
    assert prefs.load() == {}
    assert prefs.apply({"set": {"pad.x": "1"}})
    assert prefs.load() == {"pad.x": "1"}


def test_boot_script_seeds_before_main_and_cannot_close_its_tag(prefs):
    prefs.apply({"set": {"pad.hint.mymachines": "1", "pad.evil": "</script><b>"}})
    import os
    from pinball_decryptor.webui.server import STATIC_DIR
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        html = prefs.page(f.read())
    assert prefs.MARKER not in html
    boot = html.index('"pad.hint.mymachines":"1"')
    assert boot < html.index('src="/static/js/main.js"')
    assert "</script><b>" not in html
    assert html.count("<script>") == 1


class _Pad:
    token = "tok"


def _req(port, path, body=None, token=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                 data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-PAD-Token", token)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode("utf-8")


def test_server_saves_with_token_and_serves_it_on_the_next_start(prefs):
    from pinball_decryptor.webui.server import WebServer
    first = WebServer(_Pad())
    first.start()
    try:
        with pytest.raises(urllib.error.HTTPError):
            _req(first.port, "/api/prefs", {"set": {"pad.hint.mymachines": "1"}})
        assert prefs.load() == {}
        assert '"ok":true' in _req(first.port, "/api/prefs",
                                   {"set": {"pad.hint.mymachines": "1"}}, token="tok")
    finally:
        first.stop()
    second = WebServer(_Pad())                      # a new launch, a new port
    second.start()
    try:
        assert '"pad.hint.mymachines":"1"' in _req(second.port, "/")
    finally:
        second.stop()
