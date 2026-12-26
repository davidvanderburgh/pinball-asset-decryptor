"""PAD-1942: work without a project.

David: "We shouldn't force selecting a project ... if i'm setting up a key
server or visual pinball or emulating, i don't need to make a project. Maybe
just lock all the other tabs until a project is made?"

- Project > Close project saves the open project and leaves the app on none.
- With no project, every tab that keeps its work in a project is locked (the
  rail greys it, its page opens under a banner offering New / Open project);
  the card, play and machine tabs stay open.
"""
import json
import os
import shutil
import subprocess
import types

import pytest

from pinball_decryptor.app import App

_JS = os.path.join(os.path.dirname(__file__), "..", "pinball_decryptor",
                   "webui", "static", "js")

#: tabs that keep their changes in a project: locked with no project open
PROJECT_TABS = ("modes", "defaults", "vmodes", "playopts", "svcmenu",
                "attract", "lights", "color")
#: tabs that work with no project at all
FREE_TABS = ("card", "extract", "partitions", "compare", "emulate",
             "emulate_jjp", "emulate_spike1", "emulate_ap", "emulate_bof",
             "emulate_dp", "emulate_spooky", "emulate_pb", "emulate_cgc", "emulate_sam", "key_server",
             "vpx", "network", "plugins", "multiboot", "testcard")

_RUN = r"""
import { tabLock } from "./locks.js";
const tabs = JSON.parse(process.argv[2]);
const out = {};
for (const t of tabs) {
  const lock = tabLock(t, null, true);
  out[t.ns] = { none: lock ? lock.need : null,
                open: tabLock(t, { name: "p", extracted: true }, true),
                text: lock ? lock.long : "" };
}
console.log(JSON.stringify(out));
"""


def _read(*parts):
    with open(os.path.join(_JS, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_project_tabs_lock_and_play_tabs_stay_open(tmp_path):
    (tmp_path / "locks.js").write_text(_read("core", "locks.js"),
                                       encoding="utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}',
                                           encoding="utf-8")
    (tmp_path / "run.js").write_text(_RUN, encoding="utf-8")
    # the rail's own entries: no rail_needs override (needs null), except
    # the ones the tabs set themselves (color.py, network.py, plugins.py)
    own = {"color": "project", "network": "none", "plugins": "none"}
    tabs = [{"ns": ns, "label": ns, "needs": own.get(ns)}
            for ns in PROJECT_TABS + FREE_TABS]
    run = subprocess.run([shutil.which("node"), str(tmp_path / "run.js"),
                          json.dumps(tabs)], capture_output=True, text=True,
                         timeout=60, cwd=str(tmp_path))
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    for ns in PROJECT_TABS:
        assert got[ns]["none"] == "project", ns
        assert got[ns]["open"] is None, ns            # a project unlocks it
        assert "none is open" in got[ns]["text"]
    for ns in FREE_TABS:
        assert got[ns]["none"] is None, ns


def test_lock_banner_offers_new_and_open_project():
    src = _read("shell.js")
    i = src.index('if (lock.need === "project")')
    banner = src[i:i + 600]
    assert '"on_new_project"' in banner and '"on_load_project"' in banner


def test_project_menu_has_close_project():
    src = _read("shell.js")
    i = src.index('label: "Close project"')
    item = src[i:i + 400]
    assert '"on_close_project"' in item
    assert "!proj.folder" in item                     # off with no project
    with open(os.path.join(os.path.dirname(__file__), "..",
                           "pinball_decryptor", "app.py"),
              encoding="utf-8") as f:
        assert "on_close_project=self._close_project" in f.read()


def _fake(folder="C:/p/my-project", running=False):
    calls = []
    win = types.SimpleNamespace(_is_running=lambda: running)
    fake = types.SimpleNamespace(
        window=win, _project_path=folder or None,
        _project_folder=lambda: folder,
        _close_active_project=lambda: calls.append("close"))
    return fake, calls


def test_close_project_saves_then_closes(monkeypatch):
    saved = []
    monkeypatch.setattr(App, "save_project_state",
                        lambda self, f: saved.append(f))
    fake, calls = _fake()
    App._close_project(fake)
    assert saved == ["C:/p/my-project"] and calls == ["close"]


@pytest.mark.parametrize("folder,running", [("", False),
                                            ("C:/p/x", True)])
def test_close_project_does_nothing_mid_run_or_with_none(monkeypatch, folder,
                                                         running):
    saved = []
    monkeypatch.setattr(App, "save_project_state",
                        lambda self, f: saved.append(f))
    fake, calls = _fake(folder, running)
    App._close_project(fake)
    assert saved == [] and calls == []
