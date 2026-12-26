"""The boot menu and the test card on the network with no game running (Simon, 2026-11-26; core/menu_network.py).

Stern's game keeps the Wi-Fi name and password to itself (it hands them to wpa_supplicant with ADD_NETWORK /
SET_NETWORK and never writes them to a file), so a test card or a multi-boot card in its menu was off the network
until a game started. Simon chose "Type it into PAD": the Test card tab takes the network's name and password, PAD
keeps the name and the WPA key only, and the card gets /etc/init.d/padnet, which select.sh starts before the menu and
stops when a game is chosen."""
from tests import stern_cards
import hashlib
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import menu_network as MN
from pinball_decryptor.webui import testcard_core as tc
from pinball_decryptor.core import card_extras

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SELECT = os.path.join(ROOT, "tools", "spike2_emu", "codeselect", "select.sh")
CARDS = os.environ.get("PAD494_CARDS", r"D:\Pinball\images\Stern\spike2")
LE116 = stern_cards.in_library(CARDS, "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
SELECT_S3 = os.path.join(ROOT, "tools", "spike2_emu", "codeselect", "padselect_s3.sh")
S3CARDS = os.environ.get("PAD_S3_CARDS", r"D:\Pinball\images\Stern\spike3")
FALLOUT = stern_cards.in_library(S3CARDS, "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw")


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_TESTCARD_STORE", str(tmp_path / "store" / "testcard.json"))
    monkeypatch.setenv("PAD_MENU_WIFI_STORE", str(tmp_path / "store" / "menu_wifi.json"))
    tc._SHARED[:] = []
    yield
    tc._SHARED[:] = []


def test_the_key_is_wpa_supplicants_own():
    # wpa_passphrase "IEEE" "password" (the 802.11i test vector)
    assert MN.wifi_key("IEEE", "password") == "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e"
    assert MN.wifi_key("open net", "") == ""


def test_the_wifi_is_checked_in_the_users_words():
    assert MN.check_wifi("Home", "longenough") == ""
    assert MN.check_wifi("Home", "") == ""                              # an open network
    assert "1 to 32" in MN.check_wifi("", "x" * 8) and "1 to 32" in MN.check_wifi("x" * 33, "x" * 8)
    assert "8 to 63" in MN.check_wifi("Home", "short") and "8 to 63" in MN.check_wifi("Home", "x" * 64)


def test_the_cards_wifi_file_holds_the_key_not_the_password():
    key = MN.wifi_key("My Wi-Fi", "s3cret-pass")
    text = MN.wpa_conf("My Wi-Fi", key).decode()
    assert "s3cret" not in text and "psk=%s" % key in text
    assert "ssid=%s" % "My Wi-Fi".encode().hex() in text               # any name, no quoting
    assert "ctrl_interface=/var/run/padnet_wpa" in text                # never the game's own control folder
    assert "key_mgmt=NONE" in MN.wpa_conf("Cafe", "").decode()
    with pytest.raises(Exception):
        MN.wpa_conf("Home", "not-a-key")


def test_the_start_up_script():
    s = MN.SCRIPT.decode()
    assert s.startswith("#!/bin/sh\n")
    assert "udhcpc -b -R -p $RUN/eth0.pid -i eth0 -H stern-spike2" in s           # the wired port, by DHCP
    assert "wpa_supplicant -B -P $RUN/wpa.pid -i wlan0 -c $CONF -D nl80211,wext" in s
    assert "[ -s $CONF ] || return 0" in s                                          # Wi-Fi only when given
    assert "ip addr flush dev $i" in s and "ip link set $i down" in s               # stop leaves it to the game
    bash = shutil.which("bash") or shutil.which("sh")
    if bash and os.name != "nt":                    # Windows' bash.exe is WSL's launcher: it cannot take this path
        p = os.path.join(os.environ.get("TMP", "/tmp"), "padnet_syntax.sh")
        open(p, "wb").write(MN.SCRIPT)
        assert subprocess.run([bash, "-n", p]).returncode == 0
    want = MN._wanted({"wifi_name": "Home", "wifi_key": "a" * 64})
    assert want[MN.INIT][1] == 0o755 and want[MN.WPA][1] == 0o600
    assert MN.WPA not in MN._wanted({"wifi_name": "", "wifi_key": ""})


def test_select_sh_starts_it_before_the_menu_and_stops_it_for_the_game():
    s = open(SELECT, encoding="utf-8").read()
    start = s.index('"$PADNET" start >/dev/null 2>&1 &')
    menu = s.index('"$BIN" --conf "$CONF" --out "$OUT"')
    stop = s.index('"$PADNET" stop >/dev/null 2>&1')
    assert start < menu < stop
    assert 'kill "$PADNET_PID" 2>/dev/null' in s[menu:stop + 40]
    assert s.index("PADNET=/etc/init.d/padnet") < start


# ---- Spike 3 (PAD-2147): Wi-Fi only, the wired port is the card's own -----------------------------------------------
def test_the_spike3_script_joins_the_wifi_and_leaves_the_wired_port_alone():
    s = MN.SCRIPT_S3.decode()
    assert s.startswith("#!/bin/sh\n")
    code = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
    assert "eth0" not in code, "S40network brings eth0 up on a Spike 3 card, and the game keeps using it"
    assert "udhcpc -b -R -p $RUN/wlan0.pid -i wlan0 -H stern-spike3" in s
    assert "wpa_supplicant -B -P $RUN/wpa.pid -i wlan0 -c $CONF -D nl80211,wext" in s
    want = MN._wanted({"wifi_name": "Home", "wifi_key": "a" * 64}, MN.SPIKE3)
    assert want[MN.INIT] == (MN.SCRIPT_S3, 0o755) and want[MN.WPA][1] == 0o600
    assert MN._wanted({}, MN.SPIKE2)[MN.INIT][0] == MN.SCRIPT, "Spike 2 cards keep theirs"
    assert 'join the Wi-Fi network "Home"' in MN.note({"wifi_name": "Home"}, MN.SPIKE3)
    assert "wired port, which comes up by itself" in MN.note({}, MN.SPIKE3)


@pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="runs the script in a POSIX sh")
def test_the_spike3_script_runs(tmp_path):
    """SCRIPT_S3 itself, with stand-ins for ip, wpa_supplicant and udhcpc and a fake adapter: start joins wlan0,
    stop ends what start began and never touches eth0."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "calls"
    for tool in ("ip", "wpa_supplicant", "udhcpc"):
        (bin_ / tool).write_text('#!/bin/sh\necho "%s $*" >> %s\n'
                                 'while [ $# -gt 0 ]; do [ "$1" = -p ] || [ "$1" = -P ] && echo 4242 > "$2"; shift; done\n'
                                 % (tool, log))
        (bin_ / tool).chmod(0o755)
    (bin_ / "kill").write_text('#!/bin/sh\necho "kill $*" >> %s\n' % log)
    (bin_ / "kill").chmod(0o755)
    sys_ = tmp_path / "net"
    (sys_ / "wlan0").mkdir(parents=True)
    (sys_ / "eth0").mkdir()
    script = tmp_path / "padnet"
    script.write_bytes(MN.SCRIPT_S3)
    conf = tmp_path / "wpa.conf"
    env = dict(os.environ, PATH="%s:%s" % (bin_, os.environ.get("PATH", "")), PADNET_RUN=str(tmp_path / "run"),
               PADNET_CONF=str(conf), PADNET_SYS=str(sys_), PADNET_CTRL=str(tmp_path / "ctrl"))
    subprocess.run(["sh", str(script), "start"], env=env, check=True)
    assert not log.exists(), "no Wi-Fi saved: nothing started"
    conf.write_bytes(MN.wpa_conf("Home", "a" * 64))
    subprocess.run(["sh", str(script), "start"], env=env, check=True)
    # BusyBox sh (the card's own shell) runs its own ip and udhcpc applets
    # rather than the stubs on PATH, so those two are checked where they ran.
    calls = log.read_text().splitlines()
    want = ["ip link set wlan0 up", "wpa_supplicant -B -P %s/wpa.pid -i wlan0 -c %s" % (tmp_path / "run", conf),
            "udhcpc -b -R -p %s/wlan0.pid -i wlan0 -H stern-spike3" % (tmp_path / "run")]
    assert any(c.startswith("wpa_supplicant ") for c in calls)
    order = [next(k for k, w in enumerate(want) if c.startswith(w)) for c in calls]
    assert order == sorted(set(order)), calls
    log.unlink()
    subprocess.run(["sh", str(script), "stop"], env=env, check=True)
    calls = log.read_text() if log.exists() else ""
    if "ip " in calls:
        assert "ip addr flush dev wlan0" in calls and "ip link set wlan0 down" in calls
    assert "eth0" not in calls, "the wired port stays up for the game"
    assert not (tmp_path / "run" / "wpa.pid").exists()


def test_padselect_s3_starts_it_before_the_menu_and_stops_it_for_the_game():
    s = open(SELECT_S3, encoding="utf-8").read()
    start = s.index('"$PADNET" start >/dev/null 2>&1 &')
    menu = s.index('"$BIN" --conf "$CONF" --out "$OUT" --input hw')
    stop = s.index('"$PADNET" stop >/dev/null 2>&1')
    boot = s.index('[ -n "$dir" ] && boot "$dir" "$@"')
    assert start < menu < stop < boot
    assert s.index("PADNET=${PADSELECT_PADNET:-/etc/init.d/padnet}") < start


def test_it_goes_on_fallout_le_082s_locked_system_partition(tmp_path):
    """The real thing on Spike 3: Fallout LE 0.82's system partition unlocked with the user's own key, copied out,
    checked, changed with debugfs and read back."""
    keyfile = os.path.join(os.path.expanduser("~"), ".pad", "spike3_padkeys.json")
    if not (os.path.isfile(FALLOUT) and os.path.isfile(keyfile)):
        pytest.skip("no Fallout LE 0.82 card or Spike 3 key here")
    from pinball_decryptor.core import ssh_card, ssh_spike3
    from pinball_decryptor.plugins.stern import spike3_card
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    from pinball_decryptor.plugins.stern.spike3_keys import Spike3KeySource
    keys = Spike3KeySource.from_keyfile(keyfile, image_id=spike3_card.image_id(FALLOUT))
    part = tmp_path / "rootfs.img"
    ssh_spike3.export_rootfs(FALLOUT, part, key_source=keys)
    with open(part, "rb") as f:
        r = Ext4Reader(f, 0, part.stat().st_size)
        MN.inspect_root(r, MN.SPIKE3)
        with pytest.raises(card_extras.ExtrasError):
            MN.inspect_root(r, MN.SPIKE2)                   # no /etc/init.d/game: not taken for a Spike 2 card
    work = tmp_path / "work"
    work.mkdir()
    cfg = {"wifi_name": "Home", "wifi_key": MN.wifi_key("Home", "a-good-password")}
    try:
        MN.prepare_rootfs(part, work, cfg, platform=MN.SPIKE3)
    except Exception as e:                                  # noqa: BLE001
        if "debugfs" in str(e) or "e2fsck" in str(e):
            pytest.skip("no debugfs/e2fsck here: %s" % e)
        raise
    with open(part, "rb") as f:
        r = Ext4Reader(f, 0, part.stat().st_size)
        assert MN._read(r, MN.INIT, 1 << 20) == MN.SCRIPT_S3
        assert MN._read(r, MN.WPA, 4096) == MN.wpa_conf("Home", cfg["wifi_key"])
        assert ssh_card._node(r, MN.WPA)["mode"] & 0o777 == 0o600
        assert ssh_card._node(r, "/etc/init.d/S40network") is not None, "the card's own wired port untouched"
    MN.prepare_rootfs(part, work, {"wifi_name": "", "wifi_key": ""}, platform=MN.SPIKE3)
    with open(part, "rb") as f:
        r = Ext4Reader(f, 0, part.stat().st_size)
        assert ssh_card._node(r, MN.WPA) is None


def test_a_spike3_test_card_keeps_remote_access_and_the_menu_wifi(tmp_path, monkeypatch):
    """PAD-2147: a Spike 3 test card gets remote access and the menu's Wi-Fi; extra room and Wi-Fi start-up are
    left off, and the log says why."""
    from pinball_decryptor.webui import multiboot_core as mbc
    monkeypatch.setattr(mbc._mac, "enabled", lambda: False)     # on a Mac the steps would start Docker first (PAD-2321)
    from pinball_decryptor.core import card_extras as CE, ssh_card, wifi_card
    seen = []

    def fake(form, out, media, cwd=None, test_specs=None, p3_mib=0):
        seen.append(("p3", p3_mib, form.platform))
        with open(out, "wb") as f:
            f.truncate(1 << 20)
        return [("testcard", [sys.executable, "-c", "print('built')"])]

    monkeypatch.setattr(mbc, "testcard_commands", fake)
    monkeypatch.setattr(tc, "is_spike3_source", lambda path: True)
    monkeypatch.setattr(ssh_card, "apply_to_build", lambda *a, **k: seen.append("ssh") or "ssh on")
    monkeypatch.setattr(MN, "apply_to_build", lambda o, out, cfg, **k: seen.append("net") or "net on")
    monkeypatch.setattr(wifi_card, "apply_to_build", lambda *a, **k: seen.append("wifi start-up") or "")
    monkeypatch.setattr(CE, "with_pad_key", lambda text: "ssh-ed25519 AAAA pad")
    monkeypatch.setattr(CE, "validate_keys", lambda text: text)
    src = str(tmp_path / "stock.raw")
    open(src, "wb").write(b"x")
    tab = _tab()
    tab._run(src, str(tmp_path / "t.raw"), [], dict(tc.NETWORK_DEFAULTS, ssh=True, room=True, wifi=True))
    assert tab.state["msg"][0] == "ok", tab.state["msg"]
    assert seen == [("p3", 0, "s3"), "ssh", "net"]
    assert "test card: " + tc.S3_NO_NETWORK in tab._lines


def _tab():
    from pinball_decryptor.webui.tabs.testcard import TestCardTab

    class W:
        def service(self, name):
            return None
    t = TestCardTab.__new__(TestCardTab)
    t.window = W()
    t.state = {}
    t.set = lambda **kw: t.state.update(kw)
    t._lines, t._busy, t._pct, t._step, t._msg, t._cancel, t._proc = [], False, None, "", ("", ""), False, None
    t._address = lambda: ""
    return t


def test_one_saved_wifi_the_name_and_key_never_the_password():
    tab = _tab()
    assert "8 to 63" in tab.set_menu_wifi("Home", "short")
    assert tab.set_menu_wifi("Home", "a-good-password") == ""
    got = MN.saved()
    assert got["wifi_name"] == "Home" and got["wifi_key"] == MN.wifi_key("Home", "a-good-password")
    assert "a-good-password" not in open(MN.store_path(), encoding="utf-8").read()
    assert MN.shown() == {"name": "Home", "open": False, "multiboot": False}, "a page never gets the key"
    assert tab.state["network"]["wifi_name"] == "Home" and "wifi_key" not in tab.state["network"]
    assert tab.menu_wifi()["name"] == "Home" and "wifi_key" not in tab.menu_wifi()
    tab.set_menu_multiboot(True)
    assert MN.saved()["multiboot"] is True and MN.saved()["wifi_name"] == "Home"
    assert tab.set_menu_wifi("", "") == "" and MN.saved()["wifi_name"] == "" and MN.saved()["multiboot"] is True
    assert "wifi_name" not in tc.NETWORK_DEFAULTS, "kept once, for the Test card and Multi-boot tabs"


def test_the_saved_store_takes_only_a_real_key(tmp_path):
    MN.save(wifi_name="Home", wifi_key="b" * 64)
    assert MN.saved()["wifi_key"] == "b" * 64
    MN.save(wifi_name="Home", wifi_key="password")
    assert MN.saved()["wifi_name"] == "", "not a key PAD made: nothing kept"
    open(MN.store_path(), "w").write("not json")
    assert MN.saved() == MN.SAVED_DEFAULTS


def test_the_build_adds_it_with_remote_access(tmp_path, monkeypatch):
    from pinball_decryptor.webui import multiboot_core as mbc
    monkeypatch.setattr(mbc._mac, "enabled", lambda: False)     # on a Mac the steps would start Docker first (PAD-2321)
    from pinball_decryptor.core import card_extras, ssh_card
    seen = []

    def fake(form, out, media, cwd=None, test_specs=None, p3_mib=0):
        with open(out, "wb") as f:
            f.truncate(1 << 20)
        return [("testcard", [sys.executable, "-c", "print('built')"])]

    monkeypatch.setattr(mbc, "testcard_commands", fake)
    monkeypatch.setattr(ssh_card, "apply_to_build", lambda *a, **k: seen.append("ssh") or "ssh on")
    monkeypatch.setattr(MN, "apply_to_build", lambda o, out, cfg, **k: seen.append(("net", cfg)) or "net on")
    monkeypatch.setattr(card_extras, "with_pad_key", lambda text: "ssh-ed25519 AAAA pad")
    monkeypatch.setattr(card_extras, "validate_keys", lambda text: text)
    src = str(tmp_path / "stock.raw")
    open(src, "wb").write(b"x")
    tab = _tab()
    MN.save(wifi_name="Home", wifi_key="c" * 64)
    tab._run(src, str(tmp_path / "t.raw"), [], dict(tc.NETWORK_DEFAULTS, ssh=True))
    assert tab.state["msg"][0] == "ok", tab.state["msg"]
    assert seen == ["ssh", ("net", {"wifi_name": "Home", "wifi_key": "c" * 64, "multiboot": False})]
    seen.clear()
    tab._run(src, str(tmp_path / "t2.raw"), [], dict(tc.NETWORK_DEFAULTS))
    assert seen == [], "no remote access, no menu network"


def test_it_goes_on_godzilla_116s_system_partition(tmp_path):
    """The real thing: the stock card's system partition copied out, changed with debugfs, read back."""
    if not os.path.isfile(LE116):
        pytest.skip("no Godzilla LE 1.16 card here")
    from pinball_decryptor.core import ssh_card
    from pinball_decryptor.plugins.stern.ext4 import Ext4Reader
    with open(LE116, "rb") as f:
        p2 = next(p for p in ssh_card._partitions(f) if p[0] == 2 and p[1] == 0x83)
        f.seek(p2[2])
        part = tmp_path / "p2.img"
        with open(part, "wb") as out:
            left = p2[3]
            while left:
                b = f.read(min(left, 8 << 20))
                out.write(b)
                left -= len(b)
    work = tmp_path / "work"
    work.mkdir()
    cfg = {"wifi_name": "Home", "wifi_key": MN.wifi_key("Home", "a-good-password")}
    try:
        MN.prepare_rootfs(part, work, cfg)
    except Exception as e:                                  # noqa: BLE001
        if "debugfs" in str(e) or "e2fsck" in str(e):
            pytest.skip("no debugfs/e2fsck here: %s" % e)
        raise
    with open(part, "rb") as f:
        r = Ext4Reader(f, 0, part.stat().st_size)
        assert MN._read(r, MN.INIT, 1 << 20) == MN.SCRIPT
        assert MN._read(r, MN.WPA, 4096) == MN.wpa_conf("Home", cfg["wifi_key"])
        assert ssh_card._node(r, MN.WPA)["mode"] & 0o777 == 0o600
    MN.prepare_rootfs(part, work, {"wifi_name": "", "wifi_key": ""})    # Forget: the Wi-Fi file goes
    with open(part, "rb") as f:
        r = Ext4Reader(f, 0, part.stat().st_size)
        assert ssh_card._node(r, MN.WPA) is None and MN._read(r, MN.INIT, 1 << 20) == MN.SCRIPT
    assert hashlib.md5(MN.SCRIPT).hexdigest()


# ---- the Multi-boot tab ---------------------------------------------------------------------------------------------
def test_multi_boot_puts_it_on_after_the_write_and_before_the_flash():
    """Simon (2026-11-26): "Add to Multi-boot tab". After a build, update or menu-only apply, when the Menu settings
    ask for it and the card has remote access; then the flash."""
    import inspect
    from pinball_decryptor.webui import multiboot_core as mbc
    src = inspect.getsource(mbc.MultibootPanel._do_build_flash)
    i = src.index("after = self._with_menu_network(after)")
    assert src.index("self._flash(fresh=") < i < src.index("self.apply_to_card(after=after)")
    step = inspect.getsource(mbc.MultibootPanel._with_menu_network)
    assert 'want["multiboot"]' in step and "MN.has_remote_access(out)" in step
    assert 'getattr(backend_for(self.form()), "menu_network", "") != "pad"' in step, "Spike 2 and 3 cards only"
    from pinball_decryptor.webui.multiboot_backend import BACKENDS
    assert {k for k, be in BACKENDS.items() if be.menu_network == "pad"} == {"stern", "s3"}
    # PAD-2500: a Barrels of Fun game turns its own Wi-Fi on, once it runs; the other makers' systems do it first
    assert not BACKENDS["bof"].menu_network and BACKENDS["jjp"].menu_network == "own"
    assert "MN.apply_to_build(out, out, want, log=log)" in step
    assert step.index("MN.apply_to_build") < step.index("after()", step.index("def fin"))
    # the drain must keep coming back until it is done: the first real build never said so, nor flashed
    assert "self._net_busy = True" in step and "self._kick_drain()" in step
    assert 'getattr(self, "_net_busy", False)' in inspect.getsource(mbc.MultibootPanel._drain)


def test_multi_boot_step_runs_then_flashes(tmp_path, monkeypatch):
    from pinball_decryptor.webui import multiboot_core as mbc
    out = tmp_path / "card.raw"
    out.write_bytes(b"x")
    calls = []

    class P:
        _card_device = None
        _out_var = type("V", (), {"get": lambda self: str(out)})()
        form = lambda self: type("F", (), {"platform": "stern"})()
        _write = lambda self, t: calls.append(("say", t))
        _ok = lambda self, t: calls.append(("ok", t))
        _error = lambda self, t: calls.append(("err", t))
        _log_sink = lambda self, t: None
        _ui = lambda self, fn: fn()
        _kick_drain = lambda self: None
    monkeypatch.setattr(mbc, "backend_for", lambda f: type("B", (), {"key": "stern", "menu_network": "pad"})())
    monkeypatch.setattr(mbc.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda s: target()})())
    monkeypatch.setattr(MN, "has_remote_access", lambda p: True)
    monkeypatch.setattr(MN, "apply_to_build", lambda o, d, cfg, log=None: calls.append(("net", cfg["wifi_name"])) or "on")
    step = mbc.MultibootPanel._with_menu_network(P(), lambda: calls.append("flash"))
    step()
    assert calls == ["flash"], "not asked for in the Menu settings: straight to the flash"
    MN.save(multiboot=True, wifi_name="Home", wifi_key="d" * 64)
    calls.clear()
    step()
    assert ("net", "Home") in calls and calls[-1] == "flash"
    monkeypatch.setattr(MN, "has_remote_access", lambda p: False)
    calls.clear()
    step()
    assert calls[0][0] == "say" and "no remote access" in calls[0][1] and calls[-1] == "flash"


def test_the_multi_boot_menu_settings_offer_it():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "multiboot.js"),
              encoding="utf-8").read()
    assert '${w.menu_network ? html`<${MbNetwork} />` : null}' in js
    assert 'label="Start the network while the menu shows (the card needs remote access)"' in js
    assert 'import { MenuWifi } from "../core/menu_wifi.js";' in js
    panel = open(os.path.join(ROOT, "pinball_decryptor", "webui", "multiboot_panel.py"), encoding="utf-8").read()
    assert '"menu_network": be.menu_network == "pad",' in panel       # PAD-2147: Spike 3 cards too
    shared = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "core", "menu_wifi.js"),
                  encoding="utf-8").read()
    assert 'call("testcard.scan_wifi", where)' in shared and 'placeholder="network name"' in shared
