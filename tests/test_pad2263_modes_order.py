"""PAD-2263: the modes list is sorted by name either way, or kept in an order of the person's own."""

import json
import os
import shutil
import subprocess

import pytest

from pinball_decryptor.webui import modes_order as MO
from tests.webui_harness import web_app

JS = os.path.join(os.path.dirname(MO.__file__), "static", "js", "tabs", "modes_order.js")


def test_the_choice_is_saved_and_read_back(tmp_path, monkeypatch):
    monkeypatch.delenv("PAD_UI_CAPTURE", raising=False)
    with web_app(tmp_path / "a", mfr="stern") as w:
        svc = w.window.service("modes")
        assert svc.get("list_orders") == {}
        monkeypatch.delenv("PAD_UI_CAPTURE", raising=False)
        saved = []
        monkeypatch.setattr(w.app, "_save_settings", lambda: saved.append(json.loads(json.dumps(w.app._settings))))
        assert svc.order_set("project:c:/x", "mine", ["b", "a", "b", ""])
        assert svc.order_set("jjp:Wonka", "name_desc")
        assert not svc.order_set("project:c:/x", "sideways", ["a"])
        assert not svc.order_set("", "name")
        want = {"project:c:/x": {"sort": "mine", "order": ["b", "a"]}, "jjp:Wonka": {"sort": "name_desc", "order": []}}
        assert svc.get("list_orders") == want
        assert saved[-1][MO.SETTINGS_KEY] == want
    with web_app(tmp_path / "b", mfr="stern", settings={MO.SETTINGS_KEY: dict(want, bad=3, worse={"sort": "x"})}) as w:
        assert w.window.service("modes").get("list_orders") == want


def test_only_so_many_lists_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(MO, "MAX_LISTS", 2)
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("modes")
        for scope in ("a", "b", "a", "c"):
            svc.order_set(scope, "name")
        assert set(svc.get("list_orders")) == {"a", "c"}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_sorts_the_rows():
    with open(JS, encoding="utf-8") as f:
        src = f.read()
    # the two pure functions, without the page's imports
    part = src[src.index("const byName"):src.index("export function useModeOrder")].replace("export ", "")
    script = part + """
const rows = ["drop_10", "Drop_2", "UserMode1", "drop_1"].map((name, i) => ({ name, slug: "s" + i }));
const go = (kept) => sortModes(rows, (r) => r.slug, kept).map((r) => r.name).join(" ");
console.log(JSON.stringify([go(), go({ sort: "name_desc" }), go({ sort: "mine", order: ["s2", "gone", "s0"] }),
  projectScope("C:\\\\My Games\\\\X\\\\"), projectScope("c:/my games/x"), projectScope("")]));
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert json.loads(out) == ["drop_1 Drop_2 drop_10 UserMode1", "UserMode1 drop_10 Drop_2 drop_1",
                               "UserMode1 drop_10 drop_1 Drop_2",      # the ones it does not name go last
                               "project:c:/my games/x", "project:c:/my games/x", ""]
