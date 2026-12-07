"""The JJP security key on another PC, over USB/IP (PAD-529).

plugins/jjp/remote_key.py: the setting, the one shell script every verb runs
(driven here against a fake ``usbip`` client, so the lease rules are tested
without a kernel), the extract pipeline's branch and the Emulate tab's.  The
real transport - a USB/IP server, vhci-hcd, the key in sysfs - is proven by
tools/jjp_emu/usbip_standin.py, which needs WSL and is not run here.
"""

import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.jjp import remote_key as rk

R = rk.Remote("192.168.1.20", 3240, "1-4")


# ------------------------------------------------------------- the setting
@pytest.mark.parametrize("text,want", [
    ("192.168.1.20", ("192.168.1.20", 3240)),
    ("keybox", ("keybox", 3240)),
    ("keybox.lan:3241", ("keybox.lan", 3241)),
    (" 10.0.0.5 ", ("10.0.0.5", 3240)),
])
def test_server_takes_a_name_or_ipv4_and_an_optional_port(text, want):
    assert rk.parse_server(text) == want


@pytest.mark.parametrize("text", [
    "", "a b", "host;reboot", "$(id)", "host:0", "host:99999", "host:x",
    "-r", "a..b", "'q'", "host`x`",
])
def test_server_refuses_anything_a_shell_could_read_as_more(text):
    with pytest.raises(ValueError):
        rk.parse_server(text)


@pytest.mark.parametrize("ok", ["1-4", "3-1.2", "12-10.1.3"])
def test_busid_as_servers_list_it(ok):
    assert rk.parse_busid(ok) == ok


@pytest.mark.parametrize("bad", ["", "1", "1-", "a-1", "1-4;x", "0529:0001"])
def test_busid_refuses_the_rest(bad):
    with pytest.raises(ValueError):
        rk.parse_busid(bad)


def test_only_a_complete_valid_entry_is_a_key_server():
    assert rk.from_settings(None) is None
    assert rk.from_settings({"where": "local", "server": "h",
                             "busid": "1-4"}) is None
    assert rk.from_settings({"where": "usbip", "server": "",
                             "busid": "1-4"}) is None
    assert rk.from_settings({"where": "usbip", "server": "h",
                             "busid": "1-"}) is None
    # PAD-1416: an empty bus id is complete - the server's one key
    assert rk.from_settings({"where": "usbip", "server": "h",
                             "busid": ""}) == rk.Remote("h", 3240, "")
    assert rk.from_settings({"where": "usbip", "server": "h:3241",
                             "busid": "2-1"}) == rk.Remote("h", 3241, "2-1")


def test_env_overrides_the_setting(monkeypatch):
    rk.configure({"where": "local"})
    assert rk.current() is None
    monkeypatch.setenv(rk.ENV, "keybox:3241/1-5")
    assert rk.current() == rk.Remote("keybox", 3241, "1-5")
    monkeypatch.setenv(rk.ENV, "bad host/1-5")
    assert rk.current() is None


def test_describe_leaves_the_usual_port_out():
    assert rk.describe(R) == "bus 1-4 on 192.168.1.20"
    assert rk.describe(rk.Remote("h", 3241, "1-4")) == "bus 1-4 on h:3241"


def test_the_command_carries_no_dollar_for_wsl_to_eat():
    cmd = rk.command("attach", R, "extract",
                     client="/mnt/c/Program Files/usbipd-win/WSL/usbip")
    assert "$" not in cmd and "`" not in cmd
    assert cmd.endswith("-- attach '/mnt/c/Program Files/usbipd-win/WSL/usbip'"
                        " 192.168.1.20 3240 1-4 extract")


def test_the_command_rechecks_what_reaches_the_shell():
    with pytest.raises(ValueError):
        rk.command("attach", rk.Remote("h;id", 3240, "1-4"), "extract")
    with pytest.raises(ValueError):
        rk.command("attach", R, "Bad Tag")
    with pytest.raises(ValueError):
        rk.command("rm", R, "extract")


# ------------------------------------------ the script, on a fake client
# The fake client keeps "imported" ports in a state dir and answers port /
# attach / detach / list the way usbip-utils prints them.  Its server offers
# 1-4 and 1-5; 1-5 is "in use by another PC"; host "deadhost" never answers.
FAKE = r'''
S=$FAKE_STATE
# the kernel's side (PAD-1970): vhci status, the USB device on each port
setport() {    # port sta dev busid
    awk -v n="$1" -v line="$(printf 'hs  %04d %03d 000 %s 000003 %s' "$1" "$2" "$3" "$4")" '
        $1 == "hs" && $2 + 0 == n + 0 { print line; next } { print }' \
        "$PAD_VHCI_DIR/status" > "$PAD_VHCI_DIR/st.new" && mv "$PAD_VHCI_DIR/st.new" "$PAD_VHCI_DIR/status"
}
case "$1" in --tcp-port) PORT=$2; shift 2;; *) PORT=3240;; esac
case "$1" in
port)
    echo "Imported USB devices"; echo "===================="
    for f in "$S"/port*; do [ -e "$f" ] || continue
        n=${f##*/port}; read -r url < "$f"
        echo "Port 0$n: <Port in Use> at Full Speed(12Mbps)"
        echo "       unknown vendor : unknown product (0529:0001)"
        echo "       3-1 -> $url"
        echo "           -> remote bus/dev 001/004"
    done ;;
attach)
    HOST=$3; BUS=$5
    [ "$HOST" = deadhost ] && { echo "usbip: error: tcp connect"; exit 1; }
    [ "$BUS" = 1-5 ] && { echo "usbip: error: Attach Request for 1-5 failed - Device busy (exported)"; exit 1; }
    [ "$BUS" = 1-7 ] && { echo "usbip: error: Attach Request for 1-7 failed - Device Busy - exported"; exit 1; }
    [ "$BUS" = 1-4 ] || { echo "usbip: error: Attach Request for $BUS failed - Device not found"; exit 1; }
    n=$(awk '$1 == "hs" && $3 == "004" { print $2 + 0; exit }' "$PAD_VHCI_DIR/status")
    echo "usbip://$HOST:$PORT/$BUS" > "$S/port$n"
    setport "$n" 6 "0001000$((n + 4))" "3-$((n + 1))"
    mkdir -p "$PAD_USB_DEVICES/3-$((n + 1))"
    echo 0529 > "$PAD_USB_DEVICES/3-$((n + 1))/idVendor"
    echo 0001 > "$PAD_USB_DEVICES/3-$((n + 1))/idProduct" ;;
detach)
    # like usbipd-win's static client: a port with no record here is left be
    [ -e "$S/port$3" ] || exit 0
    rm -f "$S/port$3"; setport "$3" 4 00000000 0-0
    echo "usbip: info: Port $3 is now detached!" ;;
kernel-detach)
    echo "$2" >> "$S/../sysfs-detach"
    [ -e "$S/../stuck" ] || setport "$2" 4 00000000 0-0 ;;
list)
    [ "$3" = deadhost ] && { echo "usbip: error: could not connect"; exit 1; }
    echo "Exportable USB devices"; echo " - $3"
    [ "$3" = nokeys ] && { echo "        2-1: Logitech, Inc. : Unifying Receiver (046d:c52b)"; exit 0; }
    echo "        1-4: unknown vendor : unknown product (0529:0001)"
    if [ "$3" = twokeys ]; then echo "        1-6: unknown vendor : unknown product (0529:0001)"; fi ;;
esac
'''


def _bash_head():
    """How to reach bash: here, on Windows, ``bash`` is WSL's and the
    environment does not cross into it, so the variables ride in the
    command itself (and the paths are WSL paths)."""
    if sys.platform == "win32":
        if not shutil.which("wsl.exe"):
            pytest.skip("no WSL")
        return ["wsl.exe", "-e", "bash", "-c"], True
    b = shutil.which("bash")
    if not b:
        pytest.skip("no bash")
    return [b, "-c"], False


def _posix(path):
    p = str(path).replace("\\", "/")
    if len(p) > 1 and p[1] == ":":
        p = "/mnt/" + p[0].lower() + p[2:]
    return p


@pytest.fixture
def sh(tmp_path):
    """run(cmd) -> output, with the fake client, a fake kernel (vhci status,
    USB ids, TCP table, sysfs detach) and a private lease dir."""
    head, wsl = _bash_head()
    client = tmp_path / "usbip"
    client.write_bytes(("#!/bin/bash\n" + FAKE).encode())
    client.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    vhci = tmp_path / "vhci"
    vhci.mkdir()
    (vhci / "status").write_bytes(("hub port sta spd dev      sockfd local_busid\n" + "".join(
        "hs  %04d 004 000 00000000 000000 0-0\n" % n for n in range(8))).encode())
    (tmp_path / "usb").mkdir()
    (tmp_path / "net").mkdir()
    (tmp_path / "net" / "tcp").write_bytes(
        b"  sl  local_address rem_address   st\n")
    kd = tmp_path / "kdetach"
    kd.write_bytes(("#!/bin/bash\nexec %s kernel-detach \"$1\"\n"
                    % _posix(client)).encode())
    kd.chmod(0o755)
    pre = ("export PATH=/usr/bin:/bin FAKE_STATE=%s PAD_REMOTEKEY_LEASES=%s "
           "PAD_VHCI_DIR=%s PAD_USB_DEVICES=%s PAD_PROC_NET=%s "
           "PAD_VHCI_DETACH=%s; "
           % (_posix(state), _posix(tmp_path / "leases"), _posix(vhci),
              _posix(tmp_path / "usb"), _posix(tmp_path / "net"),
              _posix(kd)))
    if wsl:
        pre += "chmod +x %s %s 2>/dev/null; " % (_posix(client), _posix(kd))

    def run(cmd):
        # the fake client stands in for usbipd-win's
        for verb in ("attach", "release", "probe"):
            cmd = cmd.replace(" -- %s '' " % verb,
                              " -- %s %s " % (verb, _posix(client)))
        out = subprocess.run(head + [pre + cmd], timeout=60,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return out.stdout.decode()

    def by_hand(host, bus="1-4"):
        """``usbip attach`` typed by someone, not by PAD."""
        return run("%s --tcp-port 3240 attach -r %s -b %s"
                   % (_posix(client), host, bus))

    def other_distro():
        """What a release in the other distro sees: usbip's records (kept
        per distro, under /run) are not there; the kernel's state is."""
        for f in state.iterdir():
            f.unlink()

    def used():
        return [int(ln.split()[1]) for ln in
                (vhci / "status").read_text().splitlines()[1:]
                if ln.split()[2] == "006"]

    run.state, run.root, run.by_hand = state, tmp_path, by_hand
    run.other_distro, run.used = other_distro, used
    return run


@pytest.fixture(autouse=True)
def _no_usbipd_win_client(monkeypatch):
    monkeypatch.setattr(rk, "client_path", lambda: "")


K4 = rk.Remote("keybox", 3240, "1-4")


def test_attach_then_release_detaches(sh):
    assert rk.probe(sh, K4) == "offered"
    assert rk.attach(sh, K4, "extract") == ("attached", "0")
    assert rk.probe(sh, K4) == "attached"
    assert rk.release(sh, K4, "extract") == ("detached", "0")
    assert not list(sh.state.iterdir())


def test_a_second_user_borrows_and_the_last_one_out_detaches(sh):
    rk.attach(sh, K4, "extract")
    assert rk.attach(sh, K4, "emulate") == ("borrowed", "0")
    assert rk.release(sh, K4, "extract") == ("kept", "emulate")
    assert (sh.state / "port0").exists()
    assert rk.release(sh, K4, "emulate")[0] == "detached"


def test_a_retry_release_and_attach_keeps_the_other_users_key(sh):
    rk.attach(sh, K4, "emulate")
    rk.attach(sh, K4, "extract")
    # the extract's retry: give back its lease and attach again
    rk.release(sh, K4, "extract")
    assert rk.attach(sh, K4, "extract") == ("borrowed", "0")
    assert (sh.state / "port0").read_text().strip() \
        == "usbip://keybox:3240/1-4"


def test_a_key_attached_before_us_is_never_detached(sh):
    sh.by_hand("keybox")
    assert rk.attach(sh, K4, "extract") == ("borrowed", "0")
    assert rk.release(sh, K4, "extract") == ("kept", "external")
    assert (sh.state / "port0").exists()
    assert sh.used() == [0]


def test_only_the_named_bus_on_the_named_server_is_ours(sh):
    sh.by_hand("otherbox")
    assert rk.attach(sh, K4, "extract") == ("attached", "1")
    rk.release(sh, K4, "extract")
    assert (sh.state / "port0").exists() and not \
        (sh.state / "port1").exists()
    assert sh.used() == [0]


# PAD-1970: the attach and the release in different WSL distros.  usbip's
# record of an attachment is per distro; the attachment is the kernel's.
def test_a_release_in_the_other_distro_still_detaches(sh):
    assert rk.attach(sh, K4, "emulate") == ("attached", "0")
    sh.other_distro()
    assert rk.probe(sh, K4) == "attached"
    assert rk.release(sh, K4, "emulate") == ("detached", "0")
    assert sh.used() == []
    # usbip could not map it there, so the kernel's own detach did
    assert (sh.root / "sysfs-detach").read_text().split() == ["0"]
    assert not list((sh.root / "leases").iterdir())
    assert rk.release(sh, K4, "emulate")[0] == "gone"


def test_an_attach_in_the_other_distro_shares_ours(sh):
    rk.attach(sh, K4, "emulate")
    sh.other_distro()
    # not attached again (the server would say busy), and not "external"
    assert rk.attach(sh, K4, "extract") == ("borrowed", "0")
    assert rk.release(sh, K4, "extract") == ("kept", "emulate")
    assert rk.release(sh, K4, "emulate") == ("detached", "0")
    assert sh.used() == []


def test_a_blank_bus_id_releases_from_the_other_distro(sh):
    assert rk.attach(sh, KB, "emulate") == ("attached", "0")
    sh.other_distro()
    assert rk.release(sh, KB, "emulate") == ("detached", "0")
    assert sh.used() == []


def test_a_key_that_will_not_detach_is_never_called_gone(sh):
    rk.attach(sh, K4, "emulate")
    sh.other_distro()
    (sh.root / "stuck").write_bytes(b"")
    assert rk.release(sh, K4, "emulate") == ("stuck", "0")
    assert sh.used() == [0]
    # the record stays, so the next try still finds it
    assert rk.probe(sh, K4) == "attached"
    (sh.root / "stuck").unlink()
    assert rk.release(sh, K4, "emulate") == ("detached", "0")


def _link(sh, ip_hex):
    with open(sh.root / "net" / "tcp", "ab") as f:
        f.write(b"   0: 0100007F:9C40 %s:0CA8 01 00000000:00000000\n"
                % ip_hex.encode())


KN = rk.Remote("10.1.2.3", 3240, "1-4")


def test_an_older_pads_attachment_is_found_by_its_connection(sh):
    """No record anywhere (an older PAD attached it in the other distro):
    the one key attached while a connection to the server is open."""
    sh.by_hand("10.1.2.3")
    _link(sh, "0302010A")
    (sh.root / "leases" / "10.1.2.3,3240,1-4").mkdir(parents=True)
    (sh.root / "leases" / "10.1.2.3,3240,1-4" / "emulate").write_bytes(b"")
    sh.other_distro()
    assert rk.release(sh, KN, "emulate") == ("detached", "0")
    assert sh.used() == []


def test_two_keys_and_no_record_are_never_called_gone(sh):
    sh.by_hand("10.1.2.3")
    sh.by_hand("10.1.2.3")
    _link(sh, "0302010A")
    sh.other_distro()
    state, ports = rk.release(sh, KN, "emulate")
    assert (state, ports.split()) == ("unsure", ["0", "1"])
    assert sh.used() == [0, 1]


def test_a_key_from_another_server_is_not_ours(sh):
    sh.by_hand("10.9.9.9")
    _link(sh, "0909090A")
    sh.other_distro()
    assert rk.release(sh, KN, "emulate")[0] == "gone"
    assert sh.used() == [0]


@pytest.mark.parametrize("state,detail,said", [
    ("detached", "0", "handed back"),
    ("kept", "extract external", "an extract, it was attached before PAD"),
    ("gone", "", "already detached"),
    ("stuck", "0", "would not detach"),
    ("unsure", "0 1", "could not tell"),
    ("failed", "timed out", "WSL did not answer (timed out)"),
])
def test_every_release_is_said(state, detail, said):
    text = rk.release_text(state, detail, K4)
    assert said in text and "bus 1-4 on keybox" in text


@pytest.mark.parametrize("remote,kind", [
    (rk.Remote("keybox", 3240, "1-5"), "busy"),
    (rk.Remote("keybox", 3240, "1-9"), "notexported"),
    (rk.Remote("deadhost", 3240, "1-4"), "unreachable"),
])
def test_each_fault_is_named(sh, remote, kind):
    with pytest.raises(rk.RemoteKeyError) as e:
        rk.attach(sh, remote, "extract")
    assert e.value.kind == kind
    assert remote.busid in str(e.value) or remote.host in str(e.value)
    # a failed attach leaves no lease folder behind
    assert rk.release(sh, remote, "extract")[0] == "gone"


def test_probe_faults(sh):
    assert rk.probe(sh, rk.Remote("deadhost", 3240, "1-4")) == "unreachable"
    assert rk.probe(sh, rk.Remote("keybox", 3240, "1-9")) == "notexported"


def test_release_of_a_key_that_is_gone_is_quiet(sh):
    assert rk.release(sh, K4, "extract")[0] == "gone"


# PAD-1416: no bus id = the server's one key (a JJP machine lending its own)
KB = rk.Remote("keybox", 3240, "")


def test_a_blank_bus_id_takes_the_one_key_the_server_offers(sh):
    assert rk.probe(sh, KB) == "offered"
    assert rk.attach(sh, KB, "emulate") == ("attached", "0")
    assert (sh.state / "port0").read_text().strip() == "usbip://keybox:3240/1-4"
    assert rk.probe(sh, KB) == "attached"
    # the extract, also with no bus id, borrows the same attachment
    assert rk.attach(sh, KB, "extract") == ("borrowed", "0")
    assert rk.release(sh, KB, "emulate") == ("kept", "extract")
    assert rk.release(sh, KB, "extract") == ("detached", "0")
    assert not list(sh.state.iterdir())
    assert rk.release(sh, KB, "extract")[0] == "gone"


def test_a_blank_bus_id_shares_with_one_named_the_same(sh):
    rk.attach(sh, K4, "extract")
    assert rk.attach(sh, KB, "emulate") == ("borrowed", "0")
    assert rk.release(sh, KB, "emulate") == ("kept", "extract")


@pytest.mark.parametrize("remote,kind,said", [
    (rk.Remote("twokeys", 3240, ""), "several", "1-4, 1-6"),
    (rk.Remote("nokeys", 3240, ""), "nokey", "no security key"),
    (rk.Remote("deadhost", 3240, ""), "unreachable", "deadhost"),
    (rk.Remote("keybox", 3240, "1-7"), "busy", "in use"),     # the real client's "Device Busy"
])
def test_a_blank_bus_id_names_what_stops_it(sh, remote, kind, said):
    with pytest.raises(rk.RemoteKeyError) as e:
        rk.attach(sh, remote, "extract")
    assert e.value.kind == kind and said in str(e.value)
    assert not list(sh.state.iterdir())


def test_a_blank_bus_id_is_a_complete_setting(monkeypatch):
    assert rk.parse_busid("", optional=True) == ""
    with pytest.raises(ValueError):
        rk.parse_busid("")
    assert rk.from_settings({"where": "usbip", "server": "192.168.1.50", "busid": ""}) \
        == rk.Remote("192.168.1.50", 3240, "")
    assert rk.describe(rk.Remote("192.168.1.50", 3240, "")) == "the key on 192.168.1.50"
    monkeypatch.setenv(rk.ENV, "192.168.1.50:3300")
    assert rk.current() == rk.Remote("192.168.1.50", 3300, "")
    assert "''" in rk.command("probe", rk.Remote("pinball", 3240, ""), client="/u")


# --------------------------------------------------- the extract pipeline
def _pipeline(monkeypatch):
    from pinball_decryptor.plugins.jjp import pipeline as P
    logs = []
    pl = P.DecryptionPipeline("x.iso", "out",
                              lambda t, lv: logs.append(t),
                              lambda i: None, lambda *a: None,
                              lambda *a: None)

    def no_win(*a, **k):
        raise AssertionError("usbipd-win in remote mode: %r" % (a,))

    pl.executor.run_win = no_win
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    monkeypatch.setattr(pl, "_dongle_visible", lambda: True)
    monkeypatch.setattr(pl, "_start_hasp_daemon", lambda *a, **k: None)
    return P, pl, logs


def test_pipeline_attaches_from_the_server_and_releases_only_its_lease(
        monkeypatch):
    P, pl, logs = _pipeline(monkeypatch)
    monkeypatch.setenv(rk.ENV, "keybox/1-4")
    calls = []
    monkeypatch.setattr(rk, "attach", lambda run, r, tag: (
        calls.append(("attach", r, tag)) or ("attached", "0")))
    monkeypatch.setattr(rk, "release", lambda run, r, tag: (
        calls.append(("release", r, tag)) or ("kept", "emulate")))
    pl._phase_dongle()
    assert calls == [("attach", K4, "extract")]
    pl._reattach_dongle()
    assert calls[1:] == [("release", K4, "extract"),
                         ("attach", K4, "extract")]
    pl._detach_dongle()
    pl._detach_dongle()             # a second cleanup has nothing to give
    assert calls[3:] == [("release", K4, "extract")]
    assert any("still in use (the emulator)" in t for t in logs)


def test_pipeline_names_the_fault_as_a_dongle_error(monkeypatch):
    P, pl, _ = _pipeline(monkeypatch)
    monkeypatch.setenv(rk.ENV, "keybox/1-5")

    def busy(run, r, tag):
        raise rk.RemoteKeyError("busy", rk.message("busy", r))

    monkeypatch.setattr(rk, "attach", busy)
    with pytest.raises(P.PipelineError) as e:
        pl._phase_dongle()
    assert "in use by another PC" in str(e.value)
    assert pl._remote_key is None


def test_pipeline_cleanup_in_remote_mode_never_detaches_by_hardware_id(
        monkeypatch):
    P, pl, _ = _pipeline(monkeypatch)
    monkeypatch.setenv(rk.ENV, "keybox/1-4")
    pl._detach_dongle()             # nothing attached by this run


def test_pipeline_local_mode_is_unchanged(monkeypatch):
    P, pl, _ = _pipeline(monkeypatch)
    monkeypatch.delenv(rk.ENV, raising=False)
    rk.configure({"where": "local"})
    seen = []
    pl.executor.run_win = lambda argv, timeout=0: (
        seen.append(argv[1:]) or (0, "", ""))
    pl._detach_dongle()
    assert seen == [["detach", "--hardware-id", "0529:0001"]]


def test_a_half_typed_network_key_is_a_problem_not_this_pc(monkeypatch):
    # PAD-1960: current() reads it as "no key server"; problem() says why,
    # so nothing falls back to the key in this PC
    monkeypatch.delenv(rk.ENV, raising=False)
    assert rk.problem_of({"where": "local"}) == ""
    assert rk.problem_of(None) == ""
    assert rk.problem_of({"where": "usbip", "server": "h", "busid": ""}) == ""
    assert "key server" in rk.problem_of({"where": "usbip", "server": "",
                                          "busid": ""})
    assert "bus ID" in rk.problem_of({"where": "usbip", "server": "h",
                                      "busid": "1-"})
    rk.configure({"where": "usbip", "server": "", "busid": "1-1"})
    assert rk.current() is None and rk.problem()
    monkeypatch.setenv(rk.ENV, "keybox/1-1")      # the env still wins
    assert rk.problem() == ""
    monkeypatch.delenv(rk.ENV)
    rk.configure({"where": "local"})
    assert rk.problem() == ""


def test_pipeline_refuses_a_half_typed_network_key(monkeypatch):
    P, pl, _ = _pipeline(monkeypatch)
    monkeypatch.delenv(rk.ENV, raising=False)
    rk.configure({"where": "usbip", "server": "", "busid": ""})
    try:
        monkeypatch.setattr(pl, "_attach_local_dongle", lambda: (_ for _ in ()).throw(
            AssertionError("took this PC's key")))
        with pytest.raises(P.PipelineError) as e:
            pl._phase_dongle()
        assert "another PC" in str(e.value)
        pl._detach_dongle()     # and cleanup never detaches this PC's key
    finally:
        rk.configure({"where": "local"})


# ------------------------------------- one distro for every key command
@pytest.fixture
def heads(monkeypatch):
    """remote_run with wsl.exe faked: which head each call used, and what
    each distro answers."""
    from pinball_decryptor.webui import emulate_jjp_core as jjp
    from pinball_decryptor.core import runtime
    monkeypatch.setitem(jjp._REMOTE_HEAD, "head", None)
    st = {"distro": "PAD-Runtime", "known": "ready", "down": set(),
          "used": [], "refreshed": 0}
    monkeypatch.setattr(runtime, "known_state", lambda: st["known"])

    def status(refresh=False, runner=None):
        st["refreshed"] += refresh
        st["known"] = "ready"
        return ("ready", "")
    monkeypatch.setattr(runtime, "status", status)
    monkeypatch.setattr(runtime, "invalidate", lambda: None)
    monkeypatch.setattr(runtime, "wsl_head", lambda root=False, runner=None: (
        ["wsl.exe"] + (["-d", st["distro"]] if st["known"] == "ready"
                       and st["distro"] else []) + ["-u", "root"]))

    class Done:
        def __init__(self, out):
            self.stdout = out

    def run(argv, **kw):
        d = argv[argv.index("-d") + 1] if "-d" in argv else "default"
        st["used"].append(d)
        return Done(b"" if d in st["down"] else b"RESULT detached 0\n")
    monkeypatch.setattr(jjp.subprocess, "run", run)
    st["run"] = jjp.remote_run
    return st


def test_a_cold_cache_asks_the_runtime_never_the_default_distro(heads):
    heads["known"] = None
    heads["run"]("x")
    assert heads["refreshed"] == 1 and heads["used"] == ["PAD-Runtime"]


def test_the_release_goes_where_the_attach_went(heads):
    heads["run"]("attach")
    heads["distro"] = "Ubuntu"          # the runtime's answer changed since
    heads["run"]("release")
    assert heads["used"] == ["PAD-Runtime", "PAD-Runtime"]


def test_a_distro_that_stops_answering_hands_over_to_the_apps(heads):
    heads["run"]("attach")
    heads["down"].add("PAD-Runtime")
    heads["distro"] = "Ubuntu"
    assert "RESULT" in heads["run"]("release")
    assert heads["used"] == ["PAD-Runtime", "PAD-Runtime", "Ubuntu"]
    heads["run"]("probe")               # and stays there
    assert heads["used"][-1] == "Ubuntu"
