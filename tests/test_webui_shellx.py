"""The app-wide menus, windows and banners on the web UI (service "shellx").

Each test builds the real WebApp in-process (tests/webui_harness.py) and
drives the shellx service the way the page does: ui.settings_action for the
gear menu, ui.banner_action for the banners, shellx.* for the windows.
Modal questions are answered by ``w.answers``.
"""

import json
import os
import sys
import time

import pytest

from tests.webui_harness import web_app

MY_EXPORTS = ("voice_quality_var", "update_interval_var",
              "set_update_check_running", "show_update_banner",
              "show_up_to_date_toast", "open_update_download_dialog")


def until(w, pred, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        w.drain()
        if pred():
            return True
        time.sleep(0.05)
    return False


def settings_of(tmp_path):
    return json.loads((tmp_path / "cfg" / "settings.json").read_text(
        encoding="utf-8"))


def _flat(rows):
    for it in rows:
        yield it
        yield from _flat(it.get("submenu") or ())


def items(w):
    """Every gear-menu row, the cascades' rows included."""
    return list(_flat(w.state("shell")["settings_items"]))


def cascade(w, label):
    for it in w.state("shell")["settings_items"]:
        if it.get("submenu") is not None and it.get("label") == label:
            return it
    return None


def item(w, iid, **match):
    for it in items(w):
        if it.get("id") == iid and all(it.get(k) == v
                                       for k, v in match.items()):
            return it
    return None


# ------------------------------------------------------------ exports
def _mfr_keys():
    from pinball_decryptor.core.registry import all_manufacturers, load_plugins
    load_plugins()
    return {m.key for m in all_manufacturers()}


@pytest.mark.parametrize("mfr", ["stern", "jjp", "spooky", "pb", "williams",
                                 "cgc", "dp", "ap", "bof", "data_east",
                                 "sega", "capcom"])
def test_my_exports_exist_for_every_manufacturer(tmp_path, mfr):
    if mfr not in _mfr_keys():
        pytest.skip("no %s plugin" % mfr)
    with web_app(tmp_path, mfr=mfr) as w:
        win = w.window
        svc = win.service("shellx")
        for name in MY_EXPORTS:
            assert getattr(win, name) == getattr(svc, name)
        stand_ins = set((getattr(win, "missing_exports", None) or {}))
        assert not stand_ins & set(MY_EXPORTS)
        # never a rail tab
        assert all(t["ns"] != "shellx" or not t["visible"]
                   for t in w.state("shell")["tabs"])
        # the gear menu is there for every manufacturer
        assert item(w, "check_updates") is not None
        assert item(w, "view_disclaimer") is not None


def test_stern_eras_keep_the_menu(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        for era in ("spike1", "whitestar", "spike2"):
            w.call("ui.set_era", era)
            assert item(w, "check_updates") is not None
            hints = w.state("shellx")["prereq_hints"]
            names = [p.name for p in w.window.current_mfr.prerequisites]
            assert set(hints) == set(names)


def test_menu_choices():
    """The voice models the transcriber knows (the Extract tab's picker),
    and the gear menu's update intervals the run logic normalises to."""
    from pinball_decryptor.core.transcribe import _MODEL_APPROX_MB
    from pinball_decryptor.webui import update_interval as ui
    from pinball_decryptor.webui.tabs import shell_extras as sx
    assert [m for m, _ in sx.VOICE_QUALITY_CHOICES] == [
        "tiny.en", "small.en", "medium.en"]
    assert all(m in _MODEL_APPROX_MB for m, _ in sx.VOICE_QUALITY_CHOICES)
    assert sx.UPDATE_INTERVAL_CHOICES is ui.UPDATE_INTERVAL_CHOICES
    assert ui.UPDATE_INTERVAL_DEFAULT in dict(ui.UPDATE_INTERVAL_CHOICES)
    for hours, _label in ui.UPDATE_INTERVAL_CHOICES:
        assert ui.normalize_update_interval(hours) == hours
    for junk in (None, "", "6h", 5, -1):
        assert ui.normalize_update_interval(junk) == \
            ui.UPDATE_INTERVAL_DEFAULT


# ---------------------------------------------------------- gear menu
def test_preview_features_is_offered_only_while_there_is_a_preview(tmp_path, monkeypatch):
    """PAD-763 released the mode maker, the one preview: the gear menu no longer offers
    Preview features... with nothing to unlock, and offers it again for a new preview
    (PAD-802's Visual Pinball is one)."""
    from pinball_decryptor.core import preview
    assert "modes" in preview.RELEASED and "modes" not in preview.FEATURES
    monkeypatch.setattr(preview, "FEATURES", {})
    with web_app(tmp_path, mfr="stern") as w:
        assert item(w, "preview_features") is None
    monkeypatch.setattr(preview, "FEATURES", {"next": "Next thing"})
    with web_app(tmp_path / "again", mfr="stern") as w:
        assert item(w, "preview_features") is not None


def test_gear_menu_groups_and_no_top_level_checks(tmp_path):
    """PAD-844: the top level only opens things (a window or a submenu);
    every choice and on/off switch sits in a submenu, where the check
    column lines its rows up.  Groups: how it runs (Updates, Save
    automatically, Logs, AI agents), upkeep (disk, prerequisites, voice
    models), then help and the rest.  The color-profile switch moved to the
    Color profile tab's Machine screen mode."""
    import sys
    from pinball_decryptor.core import preview
    with web_app(tmp_path, mfr="stern") as w:
        top = w.state("shell")["settings_items"]
        shape = [("sep" if it.get("sep") else
                  (it.get("label") + " ▸") if it.get("submenu") is not None
                  else it.get("id")) for it in top]
        want = ["Updates ▸", "Save automatically ▸", "Jobs ▸", "Logs ▸",
                "AI agents ▸"]
        if sys.platform == "win32":
            want.append("Card images ▸")        # PAD-1514
        want.append("sep")
        if sys.platform == "win32":
            want += ["disk_space", "Disk space warning ▸"]   # DragonRR 2026-12-05: its switch
        if sys.platform == "darwin":
            want.append("kept_jjp_games")       # PAD-2452
        want += ["Prerequisites ▸", "clear_voice_models", "sep"]
        if preview.FEATURES:                    # PAD-802: Visual Pinball is a preview
            want.append("preview_features")
        want += ["getting_started", "discord", "donations", "report_problem", "view_disclaimer"]
        assert shape == want
        assert not any("checked" in it for it in top)
        assert item(w, "toggle_scenes_own_colours") is None
        up = cascade(w, "Updates")["submenu"]
        assert up[0]["id"] == "check_updates"
        assert up[1] == {"header": "Check automatically"}
        assert [it["label"] for it in up[2:6]] == [
            "Only at startup", "Every hour", "Every 6 hours", "Once a day"]
        assert all(it["id"] == "update_interval" and it["radio"]
                   for it in up[2:6])
        # PAD-1024: the background download's switch, on by default
        assert up[6].get("sep")
        assert up[7]["id"] == "toggle_update_auto_download"
        assert up[7]["checked"]
        logs = cascade(w, "Logs")["submenu"]
        assert [it.get("id", "sep") for it in logs] == [
            "log_history", "project_log", "sep", "toggle_log_history"]
        agents = cascade(w, "AI agents")["submenu"]
        assert [it["id"] for it in agents] == ["toggle_agent_access",
                                               "toggle_agent_panel",
                                               "toggle_agent_allow_all",
                                               "agent_setup"]
        assert not agents[3].get("disabled")    # setting one up starts with it off (PAD-2625)
        assert cascade(w, "Voice recognition quality") is None
        assert item(w, "voice_quality") is None
        assert item(w, "clear_voice_models")["needs_idle"]
        pre = cascade(w, "Prerequisites")
        assert pre["prereq_summary"]            # the page shows the summary
        ids = [it["id"] for it in pre["submenu"]]
        assert ids == (["recheck_prereqs"] if sys.platform == "darwin"
                       else ["recheck_prereqs", "install_prereqs"])
        # a found update still leads, above the cascades
        w.run(lambda: w.window.show_update_banner("9.9.9", "u"))
        top = w.state("shell")["settings_items"]
        assert top[0]["id"] == "download_update" and top[0]["dot"]
        assert top[1].get("sep")


def test_update_interval_and_voice_quality(tmp_path):
    with web_app(tmp_path, mfr="stern",
                 settings={"update_check_hours": 24,
                           "voice_quality": "small.en"}) as w:
        win = w.window
        assert win.update_interval_var.get() == 24
        assert win.voice_quality_var.get() == "small.en"
        assert item(w, "update_interval", args=[24])["checked"]
        w.call("ui.settings_action", "update_interval", 1)
        assert win.update_interval_var.get() == 1
        assert settings_of(tmp_path)["update_check_hours"] == 1
        assert item(w, "update_interval", args=[1])["checked"]
        assert not item(w, "update_interval", args=[24])["checked"]
        # the Extract tab's picker (PAD-460) goes through the same action
        w.call("ui.settings_action", "voice_quality", "medium.en")
        assert win.voice_quality_var.get() == "medium.en"
        assert settings_of(tmp_path)["voice_quality"] == "medium.en"
        assert w.state("shellx")["voice_quality"] == "medium.en"
        assert [c["value"] for c in w.state("shellx")["voice_choices"]] == [
            "tiny.en", "small.en", "medium.en"]


def test_update_check_busy_label(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.set_update_check_running, True)
        it = item(w, "check_updates")
        assert it["label"] == "Checking for updates…" and it["disabled"]
        w.run(w.window.set_update_check_running, False)
        it = item(w, "check_updates")
        assert it["label"] == "Check for updates now" and not it["disabled"]


def test_log_history_toggle_and_seed(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    from pinball_decryptor.core import session_log
    (logs / "session.log").write_text(
        session_log.BANNER_PREFIX + "0.1 =====\nold line one\nold line two\n",
        encoding="utf-8")
    with web_app(tmp_path, mfr="stern") as w:
        seed = w.state("shellx")["log_seed"]
        assert seed and "old line two" in seed["lines"]
        assert "earlier sessions above" in seed["cut"]
        assert item(w, "toggle_log_history")["checked"] is True
        w.call("ui.settings_action", "toggle_log_history")
        assert w.state("shellx")["log_seed"] is None
        assert settings_of(tmp_path)["show_log_history"] is False
        assert item(w, "toggle_log_history")["checked"] is False
        w.call("ui.settings_action", "toggle_log_history")
        assert w.state("shellx")["log_seed"]


def test_log_views_and_save(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        w.call("ui.settings_action", "project_log")
        assert w.asked[-1]["title"] == "This project's log"
        out = tmp_path / "saved.txt"
        w.answers.append(str(out))
        assert w.call("shellx.save_log", "[12:00:00] hello") is True
        assert out.read_text(encoding="utf-8") == "[12:00:00] hello"
        assert w.asked[-1]["kind"] == "file"
        assert w.asked[-1]["title"] == "Save log as…"


@pytest.mark.parametrize("size, answers, deleted, said", [
    (None, ["ok"], False, "No Jersey Jack games are kept."),
    (7_500_000_000, ["no"], False, "free 7.5 GB"),
    (7_500_000_000, ["yes", "ok"], True, "are deleted")])
def test_a_mac_can_delete_its_kept_jersey_jack_games(tmp_path, monkeypatch, size, answers, deleted, said):
    from pinball_decryptor.plugins.jjp import executor as X
    gone = []
    monkeypatch.setattr(X.DockerExecutor, "kept_games_bytes", lambda self: size)
    monkeypatch.setattr(X.DockerExecutor, "delete_kept_games", lambda self: gone.append(1))
    with web_app(tmp_path, mfr="stern") as w:
        w.answers.extend(answers)
        w.window.service("shellx")._kept_jjp_games_work()
        assert bool(gone) is deleted and said in w.asked[-1]["message"]


def test_clear_voice_models_asks_first(tmp_path, monkeypatch):
    import pinball_decryptor.core.transcribe as tr
    called = []
    monkeypatch.setattr(tr, "clear_whisper_cache",
                        lambda: called.append(1) or (0, 0))
    with web_app(tmp_path, mfr="stern") as w:
        w.answers.append("no")
        w.call("ui.settings_action", "clear_voice_models")
        assert not called
        w.answers.extend(["yes", "ok"])
        w.call("ui.settings_action", "clear_voice_models")
        assert called
        assert w.asked[-1]["message"] == "No downloaded voice models found."


def test_prereq_actions(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        win = w.window
        seen = []
        win.cb["on_recheck_prereqs"] = lambda: seen.append("recheck")

        def fake_install():
            # the run logic asks with app.messagebox, which is the page's
            from pinball_decryptor import app as app_module
            app_module.messagebox.showinfo("Install Prerequisites", "hello")
            seen.append("install")
        win.cb["on_install_prereqs"] = fake_install
        w.call("ui.settings_action", "recheck_prereqs")
        w.call("shellx.install_prereqs")
        assert seen == ["recheck", "install"]
        assert w.asked[-1]["title"] == "Install Prerequisites"
        from pinball_decryptor import app as app_module
        from pinball_decryptor.webui import compat
        assert app_module.messagebox is compat.messagebox
        # on every desktop, a Mac included (PAD-220: Install Missing
        # installs a Mac's host tools with Homebrew or MacPorts)
        assert w.state("shell")["prereq_buttons"] is True


# ------------------------------------------------------------ updates
def test_update_banner_dismiss_and_newer(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        win = w.window
        win.cb["on_install_update"] = lambda v, inst: None
        w.run(lambda: win.show_update_banner(
            "9.9.9", "https://example.invalid/r", installer={"kind": "setup"}))
        banners = {b["id"]: b for b in w.state("shell")["banners"]}
        b = banners["update"]
        assert "v9.9.9 is available" in b["text"]
        assert [a["label"] for a in b["actions"]] == ["Install update",
                                                      "Release notes"]
        assert w.state("shell")["update"]["available"]
        assert item(w, "install_update")["label"] == "Install update v9.9.9…"
        assert w.state("shell")["gear_dots"]["update"]
        w.call("ui.banner_action", "update", "dismiss")
        assert "update" not in {b["id"] for b in w.state("shell")["banners"]}
        # the repeating check does not bring the same version back ...
        w.run(lambda: win.show_update_banner("9.9.9", "u", installer=None))
        assert "update" not in {b["id"] for b in w.state("shell")["banners"]}
        assert item(w, "download_update") is not None
        # ... a newer one does, with the plain Download button (no installer)
        w.run(lambda: win.show_update_banner("9.9.10", "u2"))
        b = {b["id"]: b for b in w.state("shell")["banners"]}["update"]
        assert [a["label"] for a in b["actions"]] == ["Download"]


def test_install_update_hands_off(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        win = w.window
        got = []
        win.cb["on_install_update"] = lambda v, inst: got.append((v, inst))
        w.run(lambda: win.show_update_banner("9.9.9", "u",
                                             installer={"kind": "appimage"}))
        b = {b["id"]: b for b in w.state("shell")["banners"]}["update"]
        assert b["actions"][0]["label"] == "Download update"
        w.call("ui.banner_action", "update", "install")
        w.call("ui.settings_action", "install_update")
        assert got == [("9.9.9", {"kind": "appimage"})] * 2


def test_up_to_date_answer(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        from pinball_decryptor import __version__
        w.run(w.window.show_up_to_date_toast)
        assert w.asked[-1]["title"] == "Up to date"
        assert w.asked[-1]["message"] == (
            "You're on the latest version (v%s)." % __version__)
        assert w.state("shellx")["update_state"] == "latest"


def test_log_link_opens_the_url_or_says_it_cannot(tmp_path, monkeypatch):
    """The log's link line (the update check's "Download: <url>") is a page
    call, and like Tk's open_link it opens off the loop; when nothing can,
    the URL goes to the clipboard and "Couldn't open your browser" says
    so."""
    from pinball_decryptor.core import desktop
    opened = []
    with web_app(tmp_path, mfr="stern") as w:
        assert "shellx.open_link" in w.ctx.registry.names()
        monkeypatch.setattr(desktop, "open_url",
                            lambda url, env=None: (opened.append(url)
                                                   or (True, "")))
        assert w.call("shellx.open_link", "https://example.invalid/r")
        assert until(w, lambda: opened == ["https://example.invalid/r"])
        time.sleep(0.2)
        w.drain()
        assert not [a for a in w.asked
                    if a.get("title") == "Couldn't open your browser"]
        seq = w.ctx.bus.last_seq
        monkeypatch.setattr(desktop, "open_url",
                            lambda url, env=None: (False, "no opener"))
        assert w.call("shellx.open_link", "https://example.invalid/r2")
        assert until(w, lambda: any(
            a.get("title") == "Couldn't open your browser" for a in w.asked))
        box = [a for a in w.asked
               if a.get("title") == "Couldn't open your browser"][-1]
        assert "https://example.invalid/r2" in box["message"]
        assert "copied to your clipboard" in box["message"]
        assert "no opener" in box["message"]
        events = [json.loads(t) for _s, t in w.ctx.bus.since(seq)[0]]
        assert {"t": "clipboard", "text": "https://example.invalid/r2"} in [
            {k: e.get(k) for k in ("t", "text")} for e in events]
        assert w.call("shellx.open_link", "") is False


def test_discord_button_opens_the_pad_server(tmp_path, monkeypatch):
    """PAD-815: the top bar's Discord button (and Settings > Join our
    Discord) opens the PAD server's permanent invite in the browser; the
    page names no URL of its own, so the link lives in one place."""
    import pathlib
    from pinball_decryptor.core import desktop
    from pinball_decryptor.webui.tabs import shell_extras
    assert shell_extras.DISCORD_URL == "https://discord.gg/343hTHykka"
    opened = []
    with web_app(tmp_path, mfr="stern") as w:
        monkeypatch.setattr(desktop, "open_url",
                            lambda url, env=None: (opened.append(url)
                                                   or (True, "")))
        assert w.call("shellx.open_discord") is True
        assert until(w, lambda: opened == [shell_extras.DISCORD_URL])
        assert item(w, "discord")["label"] == "Join our Discord"
        w.call("ui.settings_action", "discord")
        assert until(w, lambda: opened == [shell_extras.DISCORD_URL] * 2)
    js = (pathlib.Path(shell_extras.__file__).parents[1] / "static" / "js"
          / "shell.js").read_text(encoding="utf-8")
    top = js[js.index("function TopBar("):js.index("// ---", js.index("function TopBar("))]
    assert 'call("shellx.open_discord")' in top
    assert ' label="Join our Discord"' in top
    assert "discord.gg" not in js


def test_showcase_discord_buttons_open_the_channel_in_the_app(tmp_path, monkeypatch):
    """PAD-2388: the Showcase's Open Discord goes to custom-code-list in the
    Discord app, not to the server's invite in the browser."""
    import pathlib
    from pinball_decryptor.core import desktop
    from pinball_decryptor.webui.tabs import shell_extras
    opened = []
    monkeypatch.setattr(desktop, "open_discord",
                        lambda path, url: (opened.append((path, url)) or True, ""))
    with web_app(tmp_path, mfr="stern") as w:
        assert w.call("shellx.open_discord_games") is True
        path = "channels/1550540055930732584/1568320788673863851"
        assert until(w, lambda: opened == [(path, "https://discord.com/" + path)])
    js = (pathlib.Path(shell_extras.__file__).parents[1] / "static" / "js"
          / "custom_games.js").read_text(encoding="utf-8")
    assert js.count('call("shellx.open_discord_games")') == 2
    assert 'call("shellx.open_discord")' not in js


def test_first_run_theme_follows_the_os(tmp_path, monkeypatch):
    """MainWindow: initial_theme or detect_system_theme(), persisted with
    the next save; a saved theme wins."""
    from pinball_decryptor.webui import theme as tk_theme
    monkeypatch.setattr(tk_theme, "detect_system_theme", lambda: "light")
    with web_app(tmp_path, mfr="stern") as w:
        w.drain()
        assert w.state("shell")["theme"] == "light"
        assert w.window._current_theme == "light"
        w.run(w.app._save_settings)
        assert settings_of(tmp_path)["theme"] == "light"
    other = tmp_path / "second"
    other.mkdir()
    with web_app(other, mfr="stern", settings={"theme": "dark"}) as w:
        w.drain()
        assert w.state("shell")["theme"] == "dark"
        assert w.window._current_theme == "dark"


def test_tab_changes_come_from_the_window(tmp_path):
    """The window fans on_tab_changed itself (fans_tab_changes); shellx
    no longer wraps select_tab."""
    with web_app(tmp_path, mfr="stern") as w:
        assert "select_tab" not in vars(w.window)
        assert not hasattr(w.window.service("shellx"), "_hook_tab_changes")


def test_download_dialog_handle(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        cancelled = []
        h = w.run(lambda: w.window.open_update_download_dialog(
            "9.9.9", lambda: cancelled.append(1)))
        d = w.state("shellx")["download"]
        assert d["text"] == "Downloading Pinball Asset Decryptor v9.9.9…"
        assert d["detail"] == "Starting download…"
        w.run(h.set_progress, 38 * 1048576, 112 * 1048576)
        d = w.state("shellx")["download"]
        assert d["detail"] == "38 of 112 MB" and d["pct"] == 33
        w.run(h.set_progress, 5 * 1048576, 0)
        assert w.state("shellx")["download"]["detail"] == "5 MB"
        w.call("shellx.download_cancel")
        assert cancelled == [1]
        assert w.state("shellx")["download"]["detail"] == "Canceling…"
        w.run(h.close)
        assert w.state("shellx")["download"] is None


# --------------------------------------------------- stale source banner
def test_stale_source_banner_on_asset_tabs(tmp_path):
    from pinball_decryptor.core.extract_source import (stale_dismissed,
                                                       write_extract_source)
    proj = tmp_path / "proj"
    proj.mkdir()
    img = tmp_path / "card.img"
    img.write_bytes(b"a" * 100)
    write_extract_source(str(proj), str(img))
    time.sleep(1.1)
    img.write_bytes(b"b" * 200)
    with web_app(tmp_path, mfr="stern") as w:
        svc_write = w.window.service("write")
        if svc_write is None or not getattr(svc_write, "_visible", False):
            pytest.skip("no Write tab yet")
        var = w.window._exports.get("write_assets_var")
        if var is None:
            pytest.skip("write_assets_var not ported yet")
        w.run(lambda: w.window.write_assets_var.set(str(proj)))

        def banner():
            return {b["id"]: b for b in w.state("shell")["banners"]}.get(
                "stale_source")
        w.call("ui.select_tab", "write")
        assert until(w, lambda: banner() is not None)
        assert "card.img" in banner()["text"]
        w.call("ui.select_tab", "extract")
        assert until(w, lambda: banner() is None)
        w.call("ui.select_tab", "write")
        assert until(w, lambda: banner() is not None)
        w.call("ui.banner_action", "stale_source", "dismiss_source")
        assert banner() is None
        assert stale_dismissed(str(proj))
        w.call("ui.select_tab", "audio")
        time.sleep(0.3)
        w.drain()
        assert banner() is None


# ---------------------------------------------------------------- tips
def test_tips_for_each_visible_tab(tmp_path):
    from pinball_decryptor.webui.help_content import (GENERAL_CONTENT,
                                                      sections_for)
    with web_app(tmp_path, mfr="stern") as w:
        t = w.call("shellx.tips")
        assert t["title"] == "Tips — %s" % t["tab"]
        assert len(t["general"]) == len(GENERAL_CONTENT)
        for tab in t["tabs"]:
            got = w.call("shellx.tips", tab["key"])
            assert [s[0] for s in got["sections"]] == [
                s[0] for s in sections_for(tab["key"])]
            # PAD-386: each section is [title, blocks, anchor], and draws something
            for title, blocks, anchor in got["sections"] + got["general"]:
                assert blocks and anchor, title
                assert all(b["t"] in ("p", "h", "ul", "ol", "table", "note",
                                      "cards", "flow") for b in blocks), title
        w.call("ui.settings_action", "tips")      # opens without error


def test_every_rail_tab_has_tips_under_its_own_key():
    """PAD-388: the ? window looks a tab's tips up by the tab's key, so a
    HELP_CONTENT entry spelt otherwise ("Color profile" for the tab keyed
    "Color Profile") left that tab's Tips window empty."""
    from pinball_decryptor.webui.help_content import HELP_CONTENT, PREVIEW_HELP, sections_for
    from pinball_decryptor.webui.tabs import TABS
    keys = [key for _m, _ns, key, _label, _group, _icon in TABS if key]
    # a preview tab's tips are in PREVIEW_HELP (Modes; Visual Pinball, PAD-802)
    preview_tabs = {t for f in PREVIEW_HELP.values() for t in f}
    missing = [k for k in keys if not HELP_CONTENT.get(k) and k not in preview_tabs]
    assert not missing, missing
    assert not [k for k in HELP_CONTENT if k not in keys], "a key no tab has"
    assert sections_for("Color Profile")
    # Scenes borrows the scene sections of the Replace tabs and Color Profile
    assert [t for t, _b in sections_for("Scenes")] == [
        "Scenes tab", "Scene editor", "Text in a scene", "Preview colors (Scenes)",
        "Save and load scene edits"]


def test_tips_light_markdown_draws_as_blocks():
    """PAD-386: a tip's words in a light markdown become the blocks the window
    draws; plain words stay one paragraph, as they always drew."""
    from pinball_decryptor.webui.tips_render import plain, render, slug
    assert render("Just words.\nA second line.") == [
        {"t": "p", "r": [["t", "Just words.\nA second line."]]}]
    got = render("Lead with **bold**, *a word* and `code`, then [a jump](#sizes) "
                 "and [a link](https://example.com).\n\n"
                 "1. one\n2. two\n\n### A heading\n- a\n- b\n  goes on\n\n"
                 "> careful\n> - here\n\n"
                 "| Game | Clip | Save |\n|---|---|---|\n| G | ✓ | not yet |\n"
                 "| H | No. Never. | Yes |")
    assert [b["t"] for b in got] == ["p", "ol", "h", "ul", "note", "table"]
    assert got[0]["r"] == [["t", "Lead with "], ["b", "bold"], ["t", ", "],
                           ["i", "a word"], ["t", " and "], ["c", "code"],
                           ["t", ", then "], ["a", "a jump", "sizes"], ["t", " and "],
                           ["t", "a link"], ["t", "."]]
    assert got[1]["items"] == [[["t", "one"]], [["t", "two"]]]
    assert got[2]["id"] == "a-heading"
    assert got[3]["items"][1] == [["t", "b goes on"]]
    assert [b["t"] for b in got[4]["b"]] == ["p", "ul"]
    table = got[5]
    assert [r[0][1] for r in table["head"]] == ["Game", "Clip", "Save"]
    (g, clip, save), (h, no, yes) = table["rows"]
    assert g["chip"] == "" and clip["chip"] == "yes" and clip["label"] == ""
    assert save["chip"] == "part" and no["chip"] == "no" and no["r"] == [["t", "Never."]]
    assert yes["chip"] == "yes" and yes["label"] == "Yes"
    assert "G | ✓ | not yet" in plain(got)
    # picture blocks, PAD-380's table shape, a function, and a body that fails
    pics = render([{"cards": [{"icon": "check", "tone": "ok", "title": "A", "text": "**x**"}]},
                   {"flow": [{"title": "Go", "text": "y"}]},
                   {"note": lambda: "z", "kind": "warn"},
                   {"text": "t", "table": {"head": ["a"], "rows": [["1"]]}, "after": "- q"},
                   lambda: 1 / 0])
    assert [b["t"] for b in pics] == ["cards", "flow", "note", "p", "table", "ul"]
    assert pics[0]["items"][0]["r"] == [["b", "x"]] and pics[2]["kind"] == "warn"
    assert slug("1. \"Add Mothra to Godzilla's battle\"") == "1-add-mothra-to-godzillas-battle"


def test_every_tip_draws_without_stray_marks(monkeypatch):
    """PAD-386: no tip (every tab's, the General ones, and the preview features' with
    them on) leaves a markdown mark undrawn: a ** or a ]( in the words means a tip
    was written in a shape the window does not read."""
    from pinball_decryptor.core import preview
    from pinball_decryptor.webui import help_content as HD
    from pinball_decryptor.webui.tips_render import plain, render
    monkeypatch.setattr(preview, "enabled", lambda feature: True)
    tabs = set(HD.HELP_CONTENT) | {t for f in HD.PREVIEW_HELP.values() for t in f}
    seen = 0
    for tab in sorted(tabs):
        for title, body in HD.sections_for(tab):
            words = plain(render(body))
            assert words, (tab, title)
            assert "**" not in words and "](" not in words, (tab, title)
            seen += 1
    for title, body in HD.GENERAL_CONTENT:
        assert plain(render(body)), title
    assert seen > 100


# ----------------------------------------------------------- disclaimer
def test_disclaimer_text(tmp_path):
    from pinball_decryptor.webui.disclaimer_text import (DISCLAIMER_BODY,
                                                         DISCLAIMER_TITLE)
    with web_app(tmp_path, mfr="stern") as w:
        sh = w.state("shell")
        assert sh["disclaimer_text"] == DISCLAIMER_BODY
        assert sh["disclaimer_title"] == DISCLAIMER_TITLE
        w.call("ui.settings_action", "view_disclaimer")


# --------------------------------------------------------------- preview
def test_preview_features_window(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        st = w.call("shellx.preview_state")
        assert st["title"] == "Preview features"
        assert st["rows"] == []
        r = w.call("shellx.preview_unlock", "not a code")
        assert r["ok"] is False and r["message"]
        r = w.call("shellx.preview_remove", None)
        assert r["message"] == "Pick a code in the list first, then Remove."


# -------------------------------------------------------------- picker
def test_picker_cards(tmp_path):
    with web_app(tmp_path) as w:
        cards = {c["key"]: c for c in w.state("shellx")["picker"]}
        assert set(cards) == {m.key for m in w.window.manufacturers}
        for m in w.window.manufacturers:
            c = cards[m.key]
            assert c["stats"].startswith("%d game" % len(m.games))
            unsup = [g for g in c["games"] if not g["supported"]]
            n = sum(1 for g in m.games if not g.supported)
            assert len(unsup) == n
            if n:
                assert "%d unsupported" % n in c["stats"]
        if "stern" in cards:
            assert cards["stern"]["letter"] == "S"


# ------------------------------------------------------------ projects
def test_new_project_checks_and_creates(tmp_path):
    from pinball_decryptor.core import project_file
    with web_app(tmp_path, mfr="stern") as w:
        f = w.call("shellx.project_form")
        assert "stern" in {m["key"] for m in f["mfrs"]}
        r = w.call("shellx.project_new_create", str(tmp_path / "nope"),
                   "x", "stern", "")
        assert r["error"] == "Pick a location that exists."
        r = w.call("shellx.project_new_create", str(tmp_path), "a:b",
                   "stern", "")
        assert r["error"] == "Enter a usable folder name."
        r = w.call("shellx.project_new_create", str(tmp_path), "p1",
                   "stern", str(tmp_path / "missing.raw"))
        assert r["error"].startswith("The stock image doesn't exist")
        r = w.call("shellx.project_new_create", str(tmp_path), "p1",
                   "stern", "")
        assert r["ok"]
        folder = tmp_path / "p1"
        assert project_file.has_anchor(str(folder))
        assert w.window.extract_output_var.get() == str(folder)
        assert settings_of(tmp_path)["project_dir"] == str(tmp_path)
        r = w.call("shellx.project_new_create", str(tmp_path), "p1",
                   "stern", "")
        assert "already contains a project" in r["error"]


def _new_project(w, tmp_path, name="p1"):
    r = w.call("shellx.project_new_create", str(tmp_path), name, "stern", "")
    assert r["ok"], r
    return str(tmp_path / name)


def test_fork_copies_and_opens(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        src = _new_project(w, tmp_path)
        (tmp_path / "p1" / "note.txt").write_text("hi", encoding="utf-8")
        form = w.call("shellx.fork_form")
        assert form["src"] == src and form["hint"] == "p1 fork"
        r = w.call("shellx.fork_start", src, str(tmp_path), "p1 fork")
        assert r.get("ok")
        dest = tmp_path / "p1 fork"
        w.answers.append("no")
        r = w.call("shellx.fork_start", src, str(tmp_path), "p2")
        assert r.get("cancelled") and not (tmp_path / "p2").exists()
        confirm = w.asked[-1]
        assert confirm["title"] == "Save project as"
        assert "The build output isn't copied" in confirm["message"]
        w.answers.append("yes")
        r = w.call("shellx.fork_start", src, str(tmp_path), "p3")
        assert r.get("started")
        assert until(w, lambda: w.state("shellx")["job"] is None)
        assert (tmp_path / "p3" / "note.txt").read_text(
            encoding="utf-8") == "hi"
        assert not dest.exists() or not os.listdir(dest)


def test_properties_notes_and_build(tmp_path):
    from pinball_decryptor.core import project_file
    with web_app(tmp_path, mfr="stern") as w:
        folder = _new_project(w, tmp_path)
        p = w.call("shellx.properties_state")
        assert p["folder"] == folder and p["anchored"] and p["is_active"]
        assert p["game"] == w.window.current_mfr.display
        assert until(w, lambda: "Extraction" in (
            w.state("shellx")["props"] or {}).get("sizes", ""))
        assert w.call("shellx.properties_save_notes", folder, "hello\n")
        assert project_file.load_anchor(folder)["notes"] == "hello"
        assert not w.call("shellx.properties_save_notes", folder, "hello")
        w.answers.append("ok")
        assert w.call("shellx.properties_delete_build", folder) is False
        assert w.asked[-1]["message"] == "No build output to delete."
        os.makedirs(os.path.join(folder, "build"))
        with open(os.path.join(folder, "build", "x.raw"), "wb") as f:
            f.write(b"z" * 10)
        w.answers.append("yes")
        assert w.call("shellx.properties_delete_build", folder) is True
        assert not os.path.isdir(os.path.join(folder, "build"))


def test_archive_asks_and_closes_the_open_project(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        folder = _new_project(w, tmp_path)
        w.answers.append("no")
        assert w.call("shellx.project_archive", folder) is False
        assert "currently open" in w.asked[-1]["message"]
        w.answers.append("yes")
        assert w.call("shellx.project_archive", folder) is True
        assert until(w, lambda: w.state("shellx")["job"] is None)
        assert until(w, lambda: w.app._project_folder() == "")


def test_manager_lists_removes_and_locates(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        folder = _new_project(w, tmp_path)
        rows = w.call("shellx.manager_refresh")
        mine = [r for r in rows if r["folder"] == folder]
        assert mine and mine[0]["anchored"] and mine[0]["state"] == ""
        assert until(w, lambda: folder in (w.state("shellx")["pm_sizes"]
                                           or {}))
        moved = tmp_path / "moved"
        moved.mkdir()
        w.answers.append(str(moved))
        assert w.call("shellx.manager_locate", folder)
        assert str(moved) in {r["folder"]
                              for r in w.state("shellx")["pm_rows"]}
        assert w.call("shellx.manager_remove", str(moved))
        assert str(moved) not in {r["folder"]
                                  for r in w.state("shellx")["pm_rows"]}
        assert os.path.isdir(moved)                # never touched


def test_relink_and_history_without_records(tmp_path):
    with web_app(tmp_path, mfr="stern") as w:
        _new_project(w, tmp_path)
        assert w.call("shellx.relink_open") is None
        assert w.asked[-1]["title"] == "Relink moved files"
        from pinball_decryptor.core import history_log, time_machine
        # PAD-2343: the window lists the states kept too, so it opens before anything is recorded
        assert w.call("shellx.change_history") is True
        time_machine.set_limit_gb(str(tmp_path / "p1"), 0)
        assert w.call("shellx.change_history") is False
        assert w.asked[-1]["title"] == "Change history"
        history_log.record(str(tmp_path / "p1"), ["picked a sound"])
        assert w.call("shellx.change_history") is True
        path = history_log.path_for(str(tmp_path / "p1"))
        r = w.call("shellx.read_text_tail", path)
        assert any("picked a sound" in ln for ln in r["lines"])


def test_relink_finds_a_moved_file(tmp_path):
    from pinball_decryptor.core import staged_changes
    with web_app(tmp_path, mfr="stern") as w:
        folder = _new_project(w, tmp_path)
        gone = str(tmp_path / "old" / "media" / "boom.wav")
        staged_changes.save(folder, {"audio": {"sfx/a.wav": gone}})
        from pinball_decryptor.core import relink
        if not relink.recorded_sources(staged_changes.load(folder)):
            pytest.skip("sidecar layout differs")
        st = w.call("shellx.relink_open")
        assert st and st["rows"] and st["rows"][0]["file"] == "boom.wav"
        new_root = tmp_path / "new"
        (new_root / "media").mkdir(parents=True)
        (new_root / "media" / "boom.wav").write_bytes(b"RIFF")
        w.call("shellx.relink_search", str(new_root))
        assert until(w, lambda: w.state("shellx")["relink"]["can_apply"])
        w.answers.append("ok")
        assert w.call("shellx.relink_apply")
        data = staged_changes.load(folder)
        assert data["audio"]["sfx/a.wav"] == str(new_root / "media" /
                                                 "boom.wav")
        w.call("shellx.relink_close")


# ------------------------------------------------------------ disk space
def test_disk_space_window(tmp_path, monkeypatch):
    from pinball_decryptor.core import host_temp
    monkeypatch.setattr(host_temp, "usage", lambda: {
        "total": 100, "used": 60, "free": 40, "pct": 60, "drive": "C:"})
    monkeypatch.setattr(host_temp, "scan", lambda: [
        {"path": "p1", "size": 2048, "manufacturer": "Stern Pinball",
         "detail": "audio extract"},
        {"path": "p2", "size": 1024, "manufacturer": "Stern Pinball",
         "detail": "grow"}])
    deleted = []
    monkeypatch.setattr(host_temp, "delete",
                        lambda paths: deleted.extend(paths) or 1024)
    with web_app(tmp_path, mfr="stern") as w:
        w.call("shellx.disk_open")
        assert until(w, lambda: not w.state("shellx")["disk"]["busy"])
        d = w.state("shellx")["disk"]
        assert d["status"] == "Found 2 staging items using 3 KiB."
        assert d["bars"][0]["text"].startswith("WSL: not available")
        assert d["rows"][0]["text"].startswith("Windows temp (%TEMP%)")
        leaf = [r for r in d["rows"] if r["level"] == 2][-1]
        w.answers.append("no")
        assert w.call("shellx.disk_clean", leaf["leaves"]) is False
        assert w.asked[-1]["title"] == "Delete staging"
        w.answers.append("yes")
        assert w.call("shellx.disk_clean", leaf["leaves"]) is True
        assert until(w, lambda: w.state("shellx")["disk"]["status"]
                     .startswith("Freed"))
        assert deleted == ["p2"]
        assert len([r for r in w.state("shellx")["disk"]["rows"]
                    if r["level"] == 2]) == 1
        assert w.call("shellx.disk_close") is True
        assert w.state("shellx")["disk"] is None


def test_disk_space_lists_the_emulators_files_in_wsl(tmp_path, monkeypatch):
    """PAD-318: a full WSL disk said "Nothing to clean up" - the emulators'
    unpacked games and runs were never listed.  They are now, under their
    maker; a running emulator's are marked and kept."""
    from pinball_decryptor.core import host_temp, wsl_disk
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    deleted = []
    monkeypatch.setattr(wsl_disk, "delete",
                        lambda paths: deleted.extend(paths) or 7 * 2 ** 30)
    rigs = [
        {"path": "/var/tmp/pad_ap/cache/tank", "size": 7 * 2 ** 30,
         "manufacturer": "American Pinball", "detail": "Unpacked game: tank",
         "kind": "game", "live": False},
        {"path": "/var/tmp/pad_spooky/rig0", "size": 5 * 2 ** 30,
         "manufacturer": "Spooky Pinball",
         "detail": "Last run's folder (rig 0)", "kind": "run", "live": True}]
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service("shellx")
        w.call("shellx.disk_open")
        assert until(w, lambda: not w.state("shellx")["disk"]["busy"])
        svc._disk_scan_id += 1
        svc._disk_apply_scan(svc._disk_scan_id, {
            "wsl_ok": True, "wsl_usage": {"total": 100 * 2 ** 30,
                                          "used": 94 * 2 ** 30,
                                          "free": 6 * 2 ** 30, "pct": 94},
            "wsl_entries": [], "rig_entries": rigs, "host_entries": [],
            "emu_entries": []})
        d = w.state("shellx")["disk"]
        assert d["status"] == "Found 2 emulator items using 12.00 GiB."
        texts = [r["text"] for r in d["rows"]]
        assert texts[0].startswith("Emulators' files in WSL  —  2 items")
        assert "American Pinball  (1)" in texts
        assert ("Last run's folder (rig 0)  —  in use: stop its game first"
                in texts)
        w.answers.append("yes")
        assert w.call("shellx.disk_clean", None, "all") is True
        assert "running" in w.asked[-1]["message"]
        assert until(w, lambda: w.state("shellx")["disk"]["status"]
                     .startswith("Freed"))
        assert deleted == ["/var/tmp/pad_ap/cache/tank"]
        # only the running one is left, and it alone is refused
        live = [r for r in w.state("shellx")["disk"]["rows"] if r["level"] == 2]
        assert len(live) == 1
        w.answers.append("ok")
        assert w.call("shellx.disk_clean", live[0]["leaves"]) is False
        assert w.asked[-1]["title"] == "In use"


def test_freed_cards_say_windows_gets_them_back_by_reclaim(tmp_path, monkeypatch):
    """PAD-739: a user deleted 120 GB of cached cards here, read "Freed", and
    saw nothing change on his drive - the WSL disk file only shrinks when it
    is compacted.  The status says so, and the cards on the distro's own disk
    count towards what Reclaim gives back; a cache on a disk of its own
    (/mnt/wsl/...) does not."""
    from pinball_decryptor.core import host_temp
    from pinball_decryptor.webui import emu_cache
    monkeypatch.setattr(host_temp, "usage", lambda: None)
    monkeypatch.setattr(host_temp, "scan", lambda: [])
    gb = 2 ** 30
    monkeypatch.setattr(emu_cache, "drop_emu_cache",
                        lambda labels, sizes: sum(sizes[l] for l in labels))
    cards = [{"path": "gz_v1", "size": 11 * gb, "manufacturer": "Stern Spike 2",
              "detail": "gz_v1   last booted 2026-10-17 15:59"},
             {"path": "gz_v2", "size": 8 * gb, "manufacturer": "Stern Spike 2",
              "detail": "gz_v2   last booted 2026-10-14 12:57"}]
    for where, counts in (("/home/simon/cardcache", True),
                          ("/mnt/wsl/cards/cardcache", False)):
        with web_app(tmp_path, mfr="stern") as w:
            svc = w.window.service("shellx")
            w.call("shellx.disk_open")
            assert until(w, lambda: not w.state("shellx")["disk"]["busy"])
            svc._disk_scan_id += 1
            svc._disk_apply_scan(svc._disk_scan_id, {
                "wsl_ok": True, "wsl_entries": [], "rig_entries": [],
                "host_entries": [], "emu_entries": cards,
                "emu_usage": {"total": 1000 * gb, "used": 200 * gb,
                              "free": 800 * gb, "pct": 20, "dir": where},
                "vhdx": {"distro": "Ubuntu", "path": "C:/x/ext4.vhdx",
                         "size": 226 * gb, "reclaimable": 2 * gb}})
            w.answers.append("yes")
            assert w.call("shellx.disk_clean", None, "all") is True
            assert until(w, lambda: w.state("shellx")["disk"]["status"]
                         .startswith("Freed"))
            status = w.state("shellx")["disk"]["status"]
            reclaimable = svc._disk["vhdx"]["reclaimable"]
            if counts:
                assert status == ("Freed 19.00 GiB inside WSL: it goes back "
                                  "to Windows by itself once nothing is "
                                  "running, or now with Reclaim space to "
                                  "Windows, under The app's Linux.")
                assert reclaimable == 21 * gb
            else:
                assert status == "Freed 19.00 GiB."
                assert reclaimable == 2 * gb
            # PAD-1600: either disk is given back, so 19 GB owes it now
            from pinball_decryptor.core import space_keeper
            st = space_keeper.load_state()
            assert st.pop("giveback_owed") > 0
            space_keeper._save_state(st)
    assert emu_cache.on_distro_disk({"dir": "/home/pad/cardcache"})
    assert not emu_cache.on_distro_disk({"dir": "/mnt/wsl/paddata/spike2/cardcache"})
    assert not emu_cache.on_distro_disk({"dir": ""}) and not emu_cache.on_distro_disk(None)


def test_every_form_field_belongs_to_its_project(tmp_path):
    """David, 2026-09-26: "all the form entries on any of the tabs should be
    saved per project".  Every PROJECT_FIELDS field, the Write file name and
    the Write build location: set in A, at their defaults in a new B (never
    A's), A's again when A is reopened, B's again when B is."""
    from pinball_decryptor.app import PROJECT_FIELDS
    from pinball_decryptor.core import project_file
    with web_app(tmp_path, mfr="stern") as w:
        app = w.app
        a = _new_project(w, tmp_path, "A")
        mine = {}
        for key, where, kind, default in PROJECT_FIELDS:
            var = w.run(app._project_var, where)
            assert var is not None, key
            value = (not default) if kind == "bool" \
                else str(tmp_path / ("A-%s.raw" % key))
            w.run(var.set, value)
            mine[key] = value
        w.run(w.window.write_filename_var.set, "A-build.raw")
        custom_out = str(tmp_path / "A-elsewhere")
        w.run(w.window.write_output_var.set, custom_out)
        project_file.update_anchor(a, build_dir=custom_out)

        def fields():
            got = w.run(app.project_fields_state)
            return {k: got[k] for k in mine}

        defaults = {k: d for k, _w, _k, d in PROJECT_FIELDS}
        b = _new_project(w, tmp_path, "B")
        w.drain()
        assert fields() == defaults
        assert w.window.write_filename_var.get() == ""
        assert w.window.write_output_var.get() == os.path.join(b, "build")

        w.run(app._apply_project_folder, a, project_file.load_anchor(a))
        w.drain()
        assert fields() == mine
        assert w.window.write_filename_var.get() == "A-build.raw"
        assert os.path.normpath(w.window.write_output_var.get()) == \
            os.path.normpath(custom_out)

        w.run(app._apply_project_folder, b, project_file.load_anchor(b))
        w.drain()
        assert fields() == defaults
        assert w.window.write_output_var.get() == os.path.join(b, "build")


def test_top_bar_has_no_not_administrator_chip():
    """PAD-1336 named a Windows run without Administrator in the top bar; since
    PAD-1563 (GitHub issue #46) every launch is one, on purpose, so the chip
    would only ever say the normal thing."""
    from pinball_decryptor.webui.tabs import shell_extras
    assert not hasattr(shell_extras, "not_elevated_on_windows")
    js = open(os.path.join(os.path.dirname(shell_extras.__file__), "..", "static", "js", "shell.js"),
              encoding="utf-8").read()
    assert "not_admin" not in js and "Not administrator" not in js


@pytest.mark.skipif(sys.platform != "win32", reason="Manage disk space is a Windows row")
def test_pad2229_gear_dots_name_their_rows(tmp_path):
    """PAD-2229: "I don't know which rows they pertain to."  The row a gear
    dot is about wears the same dot: the update row is flagged ``dot`` (red)
    and Manage disk space ``warn`` (amber), the amount kept in its label
    without the old ⚠; the page draws both as the menu's coloured mark."""
    with web_app(tmp_path, mfr="stern") as w:
        def light():
            w.window.show_update_banner("9.9.9", "u")
            w.window.service("shellx").apply_disk_badge(1, int(3.15 * 1024 ** 3), [])
        w.run(light)
        dots = w.state("shell")["gear_dots"]
        assert dots == {"update": True, "warn": True}
        assert item(w, "download_update")["dot"]
        disk = item(w, "disk_space")
        assert disk["warn"]
        assert disk["label"] == "Manage disk space…   3.15 GiB"
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "pinball_decryptor", "webui", "static")
    with open(os.path.join(root, "js", "shell.js"), encoding="utf-8") as f:
        shell_js = f.read()
    with open(os.path.join(root, "js", "core", "ui.js"), encoding="utf-8") as f:
        ui_js = f.read()
    with open(os.path.join(root, "css", "app.css"), encoding="utf-8") as f:
        css = f.read()
    assert 'mark: it.dot ? "err" : it.warn ? "warn" : undefined' in shell_js
    assert '"● "' not in shell_js                  # the dot is drawn, not typed
    assert ui_js.count('"mi-mark " + it.mark') == 3  # cascade rows, rows, submenu rows
    assert ".menu .mi-mark.err { background: var(--err); }" in css
    assert ".menu .mi-mark.warn { background: var(--warn); }" in css
    # the gear's own tooltip says what each dot means
    assert "title=${gearTip(dots)}" in shell_js
    # PAD-2310: with the dot itself, drawn in its colour, not the words "Red dot"
    assert 'lines.push({ dot: "err", say: ' in shell_js
    assert 'lines.push({ dot: "warn", say: ' in shell_js
    assert "Red dot" not in shell_js and "Amber dot" not in shell_js
    assert 'd.className = "tip-dot " + ln.dot' in ui_js
    assert ".tip .tip-dot.err { background: var(--err); }" in css
    assert ".tip .tip-dot.warn { background: var(--warn); }" in css
