"""PAD-1790: GAME HISTORY, the operator's Off / On / Clear for the machine's own game history, in the game's service
menu. Ticked on the Service menu tab; the Write puts the row in the menu and ``history.cfg`` beside the mode runtime,
which turns pad-rec.so's recording off (the history folder's ``off`` file), on, or clears it (``wipe``)."""
import importlib.util
import inspect
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


@pytest.fixture
def project(tmp_path, monkeypatch):
    from pinball_decryptor.core import staged_changes
    side = {}
    monkeypatch.setattr(staged_changes, "load", lambda p: dict(side))
    monkeypatch.setattr(staged_changes, "save", lambda p, d: (side.clear(), side.update(d)))
    return str(tmp_path), side


def test_the_values_and_help():
    from pinball_decryptor.plugins.stern import game_history as GH
    from pinball_decryptor.plugins.stern import menu_settings as MS
    assert GH.MENU_NAMES == ("Off", "On", "Clear") and GH.MENU_DEFAULT == 2      # counted from 1: On
    assert len(GH.MENU_HELP) <= 63                                              # the machine's help line
    assert MS.SETTINGS[MS.GAME_HISTORY][1:] == ("GAME HISTORY", "Game History", 16)
    assert GH.cfg_text(0xFADE0008) == "row\t0xfade0008\n"


def test_unticked_to_start_and_wanted_once_ticked(project):
    from pinball_decryptor.plugins.stern import game_history as GH
    from pinball_decryptor.plugins.stern import service_menu as SM
    path, _side = project
    assert SM.HISTORY_KEY == GH.KEY and SM.HISTORY_KEY in SM.TICK_KEYS and SM.HISTORY_KEY not in SM.OFF_KEYS
    assert SM.HISTORY_KEY not in SM.on_keys(path)
    assert not [w for w in SM.wanted(path) if w[0] == GH.KEY]
    SM.save(path, {"on": [GH.KEY]})
    got = [w for w in SM.wanted(path) if w[0] == GH.KEY]
    assert got == [(GH.KEY, 3, ["Off", "On", "Clear"], {"default": 2, "help_text": GH.MENU_HELP})]


def test_the_cfg_file_from_a_planned_row(tmp_path):
    from pinball_decryptor.plugins.stern import engine as E

    class _S:
        live, default, where = 0x00a1b2c4, 2, "a row of its own"
    said = []
    job = E._GameHistoryMenu(lambda *a, **k: said.append(a[0]))
    job.setting = _S()
    job.done()
    assert job.ok and "On by default" in said[0]
    path = E._game_history_cfg(job, str(tmp_path))
    assert os.path.basename(path) == "history.cfg"
    assert open(path, encoding="utf-8").read() == "row\t0x00a1b2c4\n"


def test_the_write_carries_it():
    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_write as MW
    src = inspect.getsource(E)
    assert "hist_menu = (_GameHistoryMenu(log) if not _is_spike3(disk_f)" in src
    assert "online_menu, hist_menu, quiet_menu, play_menu, race_menu, duel_menu, timed_menu, msel_menu, psave_menu, pidle_menu, *extra_menus," in src
    assert "mode_plan.history_file = hist_cfg" in src
    assert 'history_file: str = ""' in inspect.getsource(MW)
    assert 'getattr(result, "history_file", "")' in inspect.getsource(MW)


def test_the_installer_and_the_emulator_carry_the_file():
    path = os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py")
    spec = importlib.util.spec_from_file_location("mode_install_gh", path)
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    assert ("history.cfg", 0o100644) in mi.EXTRA_FILES and "history.cfg" in mi.STANDALONE_FILES
    modes = os.path.join(ROOT, "tools", "spike2_emu", "modes")
    tryit = open(os.path.join(modes, "tryit.sh"), encoding="utf-8").read()
    assert 'put "$S/history.cfg" "$DUMP/history.cfg"' in tryit and tryit.count('"$DUMP"/history.cfg') == 2
    cm = open(os.path.join(modes, "cardmodes.sh"), encoding="utf-8").read()
    assert cm.count('"$DUMP/history.cfg"') == 1 and cm.count('"$DUMP"/history.cfg') == 1
    assert '[ "$HISTROW" = 0 ] && [ "$MSELROW" = 0 ] && [ "$SETROWS" = 0 ] && [ "$SMENU" = 0 ] && [ "$ICN" = 0 ]; }; then' in cm


def test_the_runtime_acts_on_a_change_only():
    src = open(RUNTIME, encoding="utf-8").read()
    assert '"/usr/local/padmode/history.cfg"' in src and '"/dump/history.cfg"' in src
    assert "hist_arm();" in src and "hist_tick();" in src
    body = src[src.index("static void hist_tick(void)\n{"):src.index("static void hist_arm(void)\n{")]
    assert "HIST_SETTLE_MS" in body and "if (!hist_boot)" in body                  # the value at boot is left as it is
    settled = src[src.index("static void hist_settled(unsigned v)"):src.index("static void hist_tick(void)\n{")]
    assert 'HIST_DIR_RT "/off"' in settled and 'HIST_DIR_RT "/wipe"' in settled and "unlink(" in settled
    # PAD-2141: the row counts from 1 (On, its default, is 2): 1 Off, 2 On, 3 Clear - 2 once read as Clear
    assert "if (v <= 1)" in settled and "else if (v == 2)" in settled and "else if (v == 3)" in settled
    assert "*(volatile" in body and "hist_at =" not in body                        # read only, never written back


def test_the_recorder_carries_out_a_wipe():
    src = open(os.path.join(ROOT, "pinball_decryptor", "resources", "remote", "pad-rec.c"), encoding="utf-8").read()
    assert 'HIST_DIR "/wipe", 0) == 0) hist_wipe();' in src


def test_the_service_menu_tab_offers_it(project):
    from pinball_decryptor.webui.tabs import svcmenu
    names = dict((k, n) for k, n, _w in svcmenu.SETTINGS)
    assert names["game_history"] == "Game History"
    assert "elif key in SM.BOOT_KEYS or key in (SM.HISTORY_KEY, SM.QUIET_KEY, SM.PLAY_KEY, SM.MSEL_KEY):" in inspect.getsource(svcmenu.ServiceMenuTab)
