"""PAD-1036: a window to watch while Restart to update swaps versions.

David: "We should have a splash screen with a cool pinball animation on it
for the user to watch while they wait for the app to restart.  Otherwise,
they may think it's broken.  We need to show this after they press
'restart' and until the new app instance comes up."

The splash is a PowerShell/WPF window started from the temp folder
(core/update_splash): the Restart click opens it before the app closes
down, on both Windows routes (the staged swap and the installer), and the
new version closes it when its first page is up.
"""

import os
import subprocess
import sys
import time

import pytest

from pinball_decryptor.core import update_splash as sp
from pinball_decryptor.webui.context import Context
from tests.test_pad1024_background_update import (  # noqa: F401
    _banner, _installer, _until, slots, staged)   # slots needs staged
from tests.webui_harness import web_app


# ------------------------------------------------------------ the script
def test_the_script_carries_the_words_and_the_waits():
    text = sp.splash_script("9.9.9", hint_after=7,
                            give_up_after=8, close_after=9)
    assert "'Pinball Asset Decryptor - updating'" in text
    assert "Updating to v9.9.9…" in text
    assert "the new version opens by itself" in text
    assert "start it from its shortcut" in text
    assert "$S.hintAfter = 7; $S.giveUpAfter = 8; $S.closeAfter = 9" in text
    assert "Add_KeyDown" in text and "Escape" in text      # never traps
    assert "Remove-Item -LiteralPath $PSCommandPath" in text


def test_it_sits_in_the_middle_of_the_primary_monitor():
    # PAD-1039: never over the app's window (wherever that was), never
    # CenterScreen (the screen under the mouse, its work area)
    text = sp.splash_script("9.9.9")
    assert ("$win.Left = ([System.Windows.SystemParameters]::"
            "PrimaryScreenWidth - $win.Width) / 2") in text
    assert ("$win.Top = ([System.Windows.SystemParameters]::"
            "PrimaryScreenHeight - $win.Height) / 2") in text
    assert "$S.placed" not in text and "$S.cx" not in text


def test_the_words_follow_the_app_language():
    tr = {"Updating to v9.9.9…": "Aktualisierung auf v9.9.9…",
          "Close": "Schließen"}
    text = sp.splash_script("9.9.9", tr=lambda t: tr.get(t, t))
    assert "Aktualisierung auf v9.9.9…" in text
    assert "'Schließen'" in text
    assert "'Pinball Asset Decryptor'" in text          # the name stays


def test_the_catalogs_have_the_words():
    from pinball_decryptor.webui.i18n import catalog
    for code in ("de", "es", "fr"):
        cat = catalog(code)
        for key in ("Updating to v9.9.9…",
                    "Still updating… the new version opens by itself "
                    "when it is ready.",
                    "This is taking longer than usual. If the app has not "
                    "opened, start it from its shortcut.", "Close"):
            assert cat.tr(key) != key, (code, key)
        assert "9.9.9" in cat.tr("Updating to v9.9.9…")


# ------------------------------------------------------------ the launch
def test_started_from_temp_with_a_console_nobody_sees(tmp_path, monkeypatch):
    """Like the swap helper (PAD-1029): never DETACHED_PROCESS, and never
    from inside the app's folder, which is about to be renamed."""
    monkeypatch.setattr(sp, "find_window", lambda title=None: 0)
    seen = {}

    def _popen(args, **kw):
        seen.update(kw, args=args)
        return "proc"
    ok, info = sp.start_splash("9.9.9", popen=_popen, platform="win32")
    assert ok and info == "proc"
    args = seen["args"]
    assert args[0] == "powershell.exe" and "-STA" in args
    script = args[-1]
    assert os.path.dirname(script) == seen["cwd"]
    assert os.path.basename(script).startswith("pad-splash-")
    assert not seen["creationflags"] & 0x00000008       # DETACHED_PROCESS
    if sys.platform == "win32":
        assert seen["creationflags"] & subprocess.CREATE_NO_WINDOW
    with open(script, encoding="utf-8-sig") as f:
        assert "Updating to v9.9.9" in f.read()
    os.unlink(script)


def test_only_on_windows_and_only_one(monkeypatch):
    ok, why = sp.start_splash("9.9.9", platform="linux")
    assert not ok and "Windows" in why
    monkeypatch.setattr(sp, "find_window", lambda title=None: 42)
    ok, why = sp.start_splash("9.9.9", platform="win32",
                              popen=lambda *a, **k: pytest.fail("started"))
    assert not ok and why == "already showing"


def test_a_launch_that_fails_says_so_and_leaves_no_script(monkeypatch):
    monkeypatch.setattr(sp, "find_window", lambda title=None: 0)
    scripts = []

    def _popen(args, **kw):
        scripts.append(args[-1])
        raise OSError("no powershell")
    ok, why = sp.start_splash("9.9.9", popen=_popen, platform="win32")
    assert not ok and "no powershell" in why
    assert not os.path.exists(scripts[0])


# ------------------------------------------------------------ the app
def _record_splash(shown, result=(True, None), order=None):
    """A stand-in start_splash that records.  Inside the ``with web_app``,
    and set directly, not through monkeypatch: the harness stubs the real
    one on enter and puts it back on exit, and a monkeypatch undone after
    that would put the harness's stub back for the rest of the worker."""
    def _start(version, **kw):
        if order is not None:
            order.append("splash")
        shown.append((version, kw))
        return result
    sp.start_splash = _start


def test_restart_to_update_opens_the_splash_before_closing(tmp_path, slots,
                                                            monkeypatch):
    """The staged swap route: the splash is up before _on_close runs (the
    emulator and WSL shutdowns are the first part of the wait)."""
    from pinball_decryptor import app as app_mod
    order, shown = [], []
    real_close = app_mod.App._on_close
    monkeypatch.setattr(app_mod.App, "_on_close",
                        lambda self: order.append("close") or real_close(self))
    with web_app(tmp_path, mfr="stern") as w:
        _record_splash(shown, order=order)
        w.run(w.app._offer_update, "9.9.9", "u", _installer())
        assert _until(w, lambda: "is ready" in (_banner(w) or {}).get(
            "text", ""))
        w.call("ui.banner_action", "update", "install")
        assert _until(w, lambda: slots["closed"])
        assert order[:2] == ["splash", "close"]
        assert [v for v, _ in shown] == ["9.9.9"]
        assert slots["swaps"]


def test_the_installer_route_opens_it_too(tmp_path, slots, monkeypatch):
    slots["stage_ok"] = False
    shown = []
    with web_app(tmp_path, mfr="stern") as w:
        _record_splash(shown)
        w.run(w.app._offer_update, "9.9.9", "u", _installer())
        assert _until(w, lambda: "is ready" in (_banner(w) or {}).get(
            "text", ""))
        w.call("ui.banner_action", "update", "install")
        assert _until(w, lambda: slots["closed"])
        assert slots["launched"] and not slots["swaps"]
        assert [v for v, _ in shown] == ["9.9.9"]


def test_a_second_restart_click_opens_no_second_one(tmp_path, slots,
                                                     monkeypatch):
    """PAD-1034's second click goes straight to the close: no new splash."""
    shown = []
    with web_app(tmp_path, mfr="stern") as w:
        _record_splash(shown)
        w.run(w.app._offer_update, "9.9.9", "u", _installer())
        assert _until(w, lambda: "is ready" in (_banner(w) or {}).get(
            "text", ""))
        w.call("ui.banner_action", "update", "install")
        assert _until(w, lambda: slots["closed"])
        w.run(w.app._swap_in_staged, w.app._bg_update)
        time.sleep(0.3)
        assert len(shown) == 1


def test_a_failed_splash_never_stops_the_restart(tmp_path, slots,
                                                 monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        _record_splash([], result=(False, "no powershell"))
        w.run(w.app._offer_update, "9.9.9", "u", _installer())
        assert _until(w, lambda: "is ready" in (_banner(w) or {}).get(
            "text", ""))
        w.call("ui.banner_action", "update", "install")
        assert _until(w, lambda: slots["closed"])
        assert slots["swaps"]


def test_the_first_page_of_a_run_dismisses_it(monkeypatch):
    """PAD-2753: when its loading screen is drawn, not when the App is made
    (tests/test_pad2753_splash_handover.py has the rest)."""
    calls = []
    monkeypatch.setattr(sp, "dismiss", lambda *a, **k: calls.append(1))
    ctx = Context()
    try:
        ctx.splash.step({"step": "drawn"})
        ctx.state_snapshot()
        ctx.splash.step({"step": "drawn"})
    finally:
        ctx.loop.stop()
    assert calls == [1]                     # once


def test_dismiss_without_a_splash_is_nothing():
    assert sp.dismiss("PAD-1036 no such window") is False


# ------------------------------------------------------------ for real
@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell/WPF")
def test_the_real_splash_shows_and_closes_on_dismiss():
    """The real script through the real launch, off every screen: its
    window is up within seconds, dismiss() (what the new version does)
    closes it, and the process ends and takes its script with it."""
    title = "PAD-1036 test splash %d" % os.getpid()
    ok, proc = sp.start_splash("9.9.9", title=title, offscreen=True)
    assert ok, proc
    script = proc.args[-1]
    try:
        end = time.time() + 30
        while time.time() < end and not sp.find_window(title):
            assert proc.poll() is None, "the splash exited (%s)" % proc.returncode
            time.sleep(0.1)
        assert sp.find_window(title), "no splash window after 30 s"
        time.sleep(1.0)                                   # a few frames
        assert proc.poll() is None                        # still running
        assert sp.dismiss(title)
        proc.wait(20)
        assert proc.returncode == 0
        assert not sp.find_window(title)
        assert not os.path.exists(script)
    finally:
        if proc.poll() is None:
            proc.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell/WPF")
def test_the_real_splash_gives_up_in_time():
    """The waits, shortened to seconds: it closes itself at CLOSE_AFTER."""
    title = "PAD-1036 test closes %d" % os.getpid()
    ok, proc = sp.start_splash("9.9.9", title=title, offscreen=True,
                               hint_after=1, give_up_after=2, close_after=4)
    assert ok, proc
    try:
        proc.wait(45)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_no_score_and_no_table_to_drain_from():
    """PAD-1312 took the score away.  PAD-2751: the old drawn table with
    its feeds and flippers is gone too; the ball never leaves the room."""
    s = sp.splash_script("9.9.9")
    assert "score" not in s.lower()
    assert "function Plunge" not in s and "$S.feeds" not in s
    assert "Shapes.Ellipse" not in s and "flipper" not in s.lower()


# ------------------------------------------- PAD-2751: the loading screen's look
"""PAD-2751, David: "The animation that runs while an update is installing
(between app versions) needs upgrading.  It should be more like the app
loading screen (pixel art) animation style and should ideally blend from
one state to the other.  like a cool zoom in effect to the app window".

The window is now the loading screen's room in small (the same sprites,
painted in Python and shown with hard pixel edges), it grows out of the
app's window at the Restart click and grows onto the new version's window
when that is up."""

import re                                                   # noqa: E402
from pathlib import Path                                    # noqa: E402

ARCADE = (Path(sp.__file__).resolve().parents[1] / "webui" / "static"
          / "js" / "arcade")


def _alpha(pic, x, y):
    return pic["data"][(y * pic["w"] + x) * 4 + 3]


def test_the_pictures_are_pixel_art_with_hard_edges():
    s = sp.splash_script("9.9.9", seed=3)
    assert "NearestNeighbor" in s               # blown up in whole pixels
    assert s.count("\nBmp '") > 40              # the sprites travel inside
    assert "Bmp 'steel'" in s and "Bmp 'part0on'" in s


def test_the_colours_are_the_loading_screens_own():
    """The Python copy of the six looks may never drift from themes.js."""
    text = (ARCADE / "themes.js").read_text(encoding="utf-8")
    seen = {}
    for name, body in re.findall(
            r"^  (\w+): \{ sky:(.*?)(?=^  \w+: \{ sky:|^\};)", text,
            re.S | re.M):
        seen[name] = {
            "line": re.search(r'line: "(#\w+)"', body).group(1),
            "metal": re.search(r'metal: "(#\w+)"', body).group(1),
            "lamps": re.findall(r'"(#\w+)"', re.search(
                r"lamps: \[(.*?)\]", body).group(1))}
    assert len(seen) >= 6
    assert {k: {"line": v["line"], "metal": v["metal"],
                "lamps": list(v["lamps"])}
            for k, v in sp._THEMES.items()} == seen


def test_one_version_always_wears_one_look():
    assert sp.look_for("2.243.0") == sp.look_for("2.243.0")
    assert sp.look_for("2.243.0") in sp._THEMES
    looks = {sp.look_for("2.%d.0" % n) for n in range(60)}
    assert looks == set(sp._THEMES)             # and every look gets a turn


def test_the_ball_is_a_round_opaque_sprite():
    ball = sp._steel()
    assert ball["w"] == ball["h"] and len(ball["data"]) == ball["w"] ** 2 * 4
    mid = ball["w"] // 2
    assert _alpha(ball, mid, mid) == 255
    assert _alpha(ball, 0, 0) == 0 and _alpha(ball, ball["w"] - 1, 0) == 0


def test_every_look_paints_every_part_lit_and_unlit():
    for look in sp._THEMES:
        layout = sp.room_layout(seed=11)
        art = sp.room_art(look, layout)
        for p in layout["parts"]:
            assert art[p["on"]]["data"] != art[p["off"]]["data"], p["kind"]
            assert art[p["on"]]["w"] == art[p["off"]]["w"]
        for l in layout["lamps"]:
            assert art[l["lit"]]["data"] != art[l["dim"]]["data"]
        for pic in art.values():
            assert len(pic["data"]) == pic["w"] * pic["h"] * 4


def test_the_room_is_laid_out_anew_each_time_with_room_for_the_ball():
    a, b = sp.room_layout(seed=1), sp.room_layout(seed=2)
    assert a != b and sp.room_layout(seed=1) == a
    assert sp.room_layout() != sp.room_layout()             # no seed: random
    for seed in range(40):
        lay = sp.room_layout(seed=seed)
        kinds = [p["kind"] for p in lay["parts"]]
        assert kinds.count("bumper") >= 2 and 1 <= kinds.count("sling") <= 2
        ball = lay["ball"]
        assert sp.BALL_R <= ball["x"] <= lay["w"] - sp.BALL_R
        assert sp.BALL_R <= ball["y"] <= lay["h"] - sp.BALL_R
        for p in lay["parts"]:                  # the ball starts in the clear
            if p["kind"] != "sling":
                import math
                assert math.hypot(ball["x"] - p["x"], ball["y"] - p["y"]) \
                    >= p["r"] + sp.BALL_R
            assert 0 < p["x"] <= lay["w"] or p["kind"] == "sling"


def test_it_grows_out_of_the_window_it_is_told():
    s = sp.splash_script("9.9.9", from_rect=(100, 50, 1280.4, 800))
    assert "$S.from = @(100, 50, 1280, 800)\n" in s
    for bad in (None, (), (1, 2, 0, 5), "x", (1, 2, 3)):
        assert "$S.from = $null\n" in sp.splash_script("9.9.9",
                                                         from_rect=bad)


def test_the_room_keeps_its_shape_and_the_card_stays_on_top():
    """David, on the first build: "make sure the aspect ratio of the
    animation is not stretched and squeezed between views. and the
    'updating' window shuold always be ABOVE both app windows"."""
    s = sp.splash_script("9.9.9", from_rect=(0, 0, 900, 900))
    assert "$win.Topmost = $true" in s and "$S.wt.Topmost = $true" in s
    # one scale for both directions wherever the card is placed
    assert "$v.scale.ScaleX = $k; $v.scale.ScaleY = $k" in s
    assert s.count(".ScaleX = ") == s.count(".ScaleY = ") == 1
    assert "[Math]::Max($big[2] / 400.0, $big[3] / 210.0)" in s  # covers it
    assert "$v.frame.Clip = $v.cut" in s        # the overhang is cut off


def test_a_maximised_window_on_a_4k_screen_still_zooms():
    assert sp.TRAVEL_MAX_PIXELS >= 3840 * 2160
    s = sp.splash_script("9.9.9")
    assert str(sp.TRAVEL_MAX_PIXELS) in s
    assert "ClientAreaAnimation" in s           # less motion asked for: fades
    assert "RenderCapability]::Tier" in s       # no graphics card: fades


def test_the_restart_click_passes_the_apps_own_window(tmp_path, slots,
                                                      monkeypatch):
    shown = []
    monkeypatch.setattr(sp, "window_rect", lambda pid=None: (1, 2, 900, 700))
    with web_app(tmp_path, mfr="stern") as w:
        _record_splash(shown)
        w.run(w.app._show_update_splash, "9.9.9")
        assert _until(w, lambda: shown)
    assert shown[0][0] == "9.9.9"
    assert shown[0][1]["from_rect"] == (1, 2, 900, 700)


def test_dismiss_says_where_the_new_window_is(monkeypatch, tmp_path):
    """The new version leaves its window's place in a temp file, then sends
    the same plain close every older splash understands."""
    monkeypatch.setattr(sp.tempfile, "gettempdir", lambda: str(tmp_path))
    posted = []
    monkeypatch.setattr(sp, "find_window", lambda title=None: 77)
    monkeypatch.setattr(sp, "_post_close",
                        lambda hwnd: posted.append(hwnd) or True)
    assert sp.dismiss("t", rect=(10, 20, 300.2, 400))
    path = tmp_path / sp.target_name("t")
    assert path.read_text() == "10 20 300 400" and posted == [77]
    # no window of its own to point at: the stale note goes, it still closes
    monkeypatch.setattr(sp, "window_rect", lambda pid=None, inside=False: None)
    assert sp.dismiss("t", wait=0)
    assert not path.exists() and posted == [77, 77]
    assert sp.target_name("t") != sp.target_name("u")


def test_dismiss_waits_a_moment_for_a_window_that_is_not_up_yet(
        monkeypatch, tmp_path):
    monkeypatch.setattr(sp.tempfile, "gettempdir", lambda: str(tmp_path))
    posted, asks = [], []
    monkeypatch.setattr(sp, "find_window", lambda title=None: 5)
    monkeypatch.setattr(sp, "_post_close",
                        lambda hwnd: posted.append(hwnd) or True)

    def rect(pid=None, inside=False):
        asks.append(1)
        return (4, 5, 600, 500) if len(asks) >= 3 else None
    monkeypatch.setattr(sp, "window_rect", rect)
    t0 = time.time()
    assert sp.dismiss("t", wait=5)
    assert time.time() - t0 < 0.5 and not posted     # the caller never waits
    end = time.time() + 5
    while time.time() < end and posted != [5]:
        time.sleep(0.02)
    assert posted == [5]
    assert (tmp_path / sp.target_name("t")).read_text() == "4 5 600 500"


def test_window_rect_never_raises():
    assert sp.window_rect(pid=1) is None        # no window of ours there
    if sys.platform != "win32":
        assert sp.window_rect() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_the_script_is_sound_powershell(tmp_path):
    ps = tmp_path / "splash.ps1"
    ps.write_text(sp.splash_script("9.9.9", from_rect=(0, 0, 1200, 800),
                                   seed=5), encoding="utf-8-sig")
    out = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "$e = $null; [void][System.Management.Automation.Language.Parser]"
         "::ParseFile('%s', [ref]$null, [ref]$e); $e.Count; $e | "
         "Select-Object -First 3 | ForEach-Object { $_.Message }" % ps],
        capture_output=True, text=True, timeout=120).stdout.split()
    assert out[:1] == ["0"], out


def _up(title, proc, secs=30):
    end = time.time() + secs
    while time.time() < end and not sp.find_window(title):
        assert proc.poll() is None, "the splash exited (%s)" % proc.returncode
        time.sleep(0.1)
    assert sp.find_window(title), "no splash window"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell/WPF")
def test_the_real_splash_is_gone_soon_after_the_new_window_is_up():
    """Off every screen and told where both windows are: it still leaves
    inside its own deadline, with exit code 0, and takes its script and the
    note of where to go with it."""
    title = "PAD-2751 test leave %d" % os.getpid()
    ok, proc = sp.start_splash("9.9.9", title=title, offscreen=True,
                               from_rect=(200, 100, 1200, 800))
    assert ok, proc
    try:
        _up(title, proc)
        time.sleep(1.5)
        t0 = time.time()
        assert sp.dismiss(title, rect=(300, 200, 1000, 700))
        proc.wait(20)
        assert time.time() - t0 < 4.0           # LEAVE_WITHIN + the exit
        assert proc.returncode == 0
        assert not os.path.exists(proc.args[-1])
        assert not os.path.exists(sp.target_path(title))
    finally:
        if proc.poll() is None:
            proc.kill()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell/WPF")
def test_a_second_close_never_waits_for_the_blend():
    title = "PAD-2751 test twice %d" % os.getpid()
    ok, proc = sp.start_splash("9.9.9", title=title, offscreen=True)
    assert ok, proc
    try:
        _up(title, proc)
        time.sleep(1.0)
        hwnd = sp.find_window(title)
        sp._post_close(hwnd)
        sp._post_close(hwnd)
        proc.wait(20)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.kill()
