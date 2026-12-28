"""PAD-2227: PAD-Runtime registers its own 32-bit ARM handler.

The WSL VM's binfmt table is shared by every distro and emptied by every WSL
restart, and PAD-Runtime has no systemd to put qemu-arm back: it only ran ARM
programs because the user's Ubuntu had been started first. runtimearm.sh now
installs docker/binfmt.sh as /usr/local/sbin/pad-binfmt-arm, points wsl.conf's
[boot] command at it (dropping the systemd=true nothing honours), and registers
the handler when no 32-bit ARM entry is enabled. ensurebuild.sh's
pad_runtime_own_arm runs it (through root) from watch.sh and setupcheck.sh.

The scripts run against fakes: PAD_BINFMT_DIR / PAD_BINFMT_CONF for the
table, PAD_WSL_CONF, PAD_SBIN and PAD_SYSTEMD for the rest.
"""
import os
import re
import subprocess

import pytest

from tests.conftest import HAS_BASH
from tests.test_spike2_rootfs_destination import _bash_path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
ARMSH = os.path.join(RIG, "runtimearm.sh")

needs_bash = pytest.mark.skipif(not (os.path.isfile(ARMSH) and HAS_BASH),
                                reason="rig or working bash not present")

CONF = (r":qemu-arm:M::\x7f\x45\x4c\x46\x01\x01\x01\x00\x00\x00\x00\x00\x00"
        r"\x00\x00\x00\x02\x00\x28\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff"
        r"\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:"
        r"/usr/libexec/qemu-binfmt/arm-binfmt-P:OPF")
ARM = "magic 7f454c4601010100000000000000000002002800"
INTEROP = "magic 4d5a"
AARCH64 = "magic 7f454c460201010000000000000000000200b700"

PAD_CONF = ("[user]\ndefault=pad\n\n[automount]\nenabled=true\n"
            'options="metadata"\n\n[interop]\nenabled=true\n'
            "appendWindowsPath=true\n\n[boot]\nsystemd=true\n")


def _text(name):
    with open(os.path.join(RIG, name), encoding="utf-8") as fh:
        return fh.read()


def _run(body, table=None, conf=PAD_CONF, systemd=False):
    """Run *body* (bash) with $W a scratch dir holding a fake table ($W/t),
    qemu-arm.conf ($W/conf), wsl.conf ($W/wsl.conf) and sbin ($W/sbin);
    $RIG is the rig. Prints what the fakes hold afterwards."""
    lines = ["set -u", "W=$(mktemp -d)", "trap 'rm -rf \"$W\"' EXIT",
             'mkdir -p "$W/t" "$W/sbin"; echo enabled > "$W/t/status"',
             "cat > \"$W/conf\" <<'EOF'", CONF, "EOF",
             'RIG=%s' % _bash_path(RIG)]
    if conf is not None:
        lines += ["cat > \"$W/wsl.conf\" <<'EOF'", conf.rstrip("\n"), "EOF"]
    table = dict(table or {})
    # Every WSL that has not lost it (PAD-2636) carries this one.
    table.setdefault("WSLInterop", ("enabled", INTEROP))
    for name, (state, magic) in table.items():
        if state is None:
            continue
        lines.append('printf "%%s\\ninterpreter /x\\nflags: F\\n%%s\\n" %s %s'
                     ' > "$W/t/%s"' % (state, magic.replace(" ", "\\ "), name))
    if systemd:
        lines.append('printf "#!/bin/sh\\n" > "$W/sd"; chmod +x "$W/sd"')
    lines += ['export PAD_BINFMT_DIR="$W/t" PAD_BINFMT_CONF="$W/conf"',
              'export PAD_WSL_CONF="$W/wsl.conf" PAD_SBIN="$W/sbin"',
              'export PAD_SYSTEMD="$W/sd"',
              body,
              'echo "== register"; cat "$W/t/register" 2>/dev/null',
              'echo "== wsl.conf"; cat "$W/wsl.conf" 2>/dev/null',
              'echo "== sbin"; ls "$W/sbin"', ""]
    out = subprocess.run(["bash", "-s"], input="\n".join(lines).encode("utf-8"),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=120)
    return out.stdout.decode("utf-8", "replace").replace("\r", "")


def _section(text, name):
    body = "\n" + text.split("== %s\n" % name, 1)[1]
    return body.split("\n== ", 1)[0][1:]


@needs_bash
def test_after_a_restart_it_registers_and_fixes_the_boot_command():
    text = _run('bash "$RIG/runtimearm.sh"; echo "RC=$?"',
                {"qemu-aarch64": ("enabled", AARCH64)})
    assert "RC=0" in text and "binfmt: registered" in text, text
    assert CONF in _section(text, "register"), text
    assert "helper: installed" in text and "wslconf: updated" in text, text
    conf = _section(text, "wsl.conf")
    assert re.search(r"\[boot\]\ncommand = \S+/sbin/pad-binfmt-arm$", conf, re.M), conf
    assert "systemd=true" not in conf, "PAD-Runtime has no systemd to honour it"
    for keep in ("[user]\ndefault=pad", 'options="metadata"',
                 "appendWindowsPath=true"):
        assert keep in conf, conf
    assert "pad-binfmt-arm" in _section(text, "sbin")


@needs_bash
def test_a_second_run_has_nothing_to_do():
    text = _run('bash "$RIG/runtimearm.sh" >/dev/null; '
                'cp "$W/wsl.conf" "$W/one"; '
                'rm -f "$W/t/register"; printf "enabled\\n%s\\n" "magic 7f454c4601010100000000000000000002002800" > "$W/t/qemu-arm"; '
                'bash "$RIG/runtimearm.sh" --check; echo "CHECK=$?"; '
                'bash "$RIG/runtimearm.sh"; echo "RC=$?"; '
                'cmp -s "$W/one" "$W/wsl.conf" && echo SAME')
    assert "CHECK=0" in text and "RC=0" in text and "SAME" in text, text
    run = text.split("CHECK=0", 1)[1].split("RC=0", 1)[0]
    assert "binfmt:" not in run and "wslconf:" not in run and \
        "helper:" not in run, text


@needs_bash
def test_somebody_elses_enabled_arm_handler_is_left_alone():
    text = _run('bash "$RIG/runtimearm.sh"; echo "RC=$?"',
                {"arm-binfmt-other": ("enabled", ARM)})
    assert "RC=0" in text and "binfmt:" not in text, text
    assert _section(text, "register").strip() == "", text


@needs_bash
def test_check_says_due_when_the_handler_is_gone():
    text = _run('bash "$RIG/runtimearm.sh" --check; echo "CHECK=$?"',
                {"qemu-aarch64": ("enabled", AARCH64)})
    assert "CHECK=1" in text, text


@needs_bash
def test_a_distro_with_systemd_keeps_systemd_true():
    text = _run('bash "$RIG/runtimearm.sh" >/dev/null; echo "RC=$?"',
                {"arm": ("enabled", ARM)}, systemd=True)
    conf = _section(text, "wsl.conf")
    assert "systemd=true" in conf and "command = " in conf, conf


@needs_bash
def test_no_wsl_conf_gets_a_boot_section():
    text = _run('bash "$RIG/runtimearm.sh" >/dev/null; echo "RC=$?"',
                {"arm": ("enabled", ARM)}, conf=None)
    conf = _section(text, "wsl.conf")
    assert conf.startswith("[boot]\ncommand = ") and "pad-binfmt-arm" in conf, conf


@needs_bash
def test_an_old_command_is_replaced_not_doubled():
    text = _run('bash "$RIG/runtimearm.sh" >/dev/null',
                {"arm": ("enabled", ARM)},
                conf="[boot]\ncommand = /old/thing\nsystemd=true\n[network]\nhostname=x\n")
    conf = _section(text, "wsl.conf")
    assert conf.count("command = ") == 1 and "/old/thing" not in conf, conf
    assert "[network]\nhostname=x" in conf, conf


@needs_bash
def test_binfmt_counts_a_lost_race_as_success():
    """Another distro's systemd registers qemu-arm between binfmt.sh's look
    and its write: the write fails, the handler is there, the run goes on."""
    body = ('cat() { printf "enabled\\n%s\\n" "magic 7f454c4601010100000000000000000002002800"'
            ' > "$W/t/qemu-arm"; return 1; }; export -f cat; export W; '
            'bash "$RIG/docker/binfmt.sh"; echo "RC=$?"; unset -f cat')
    text = _run(body, {"qemu-aarch64": ("enabled", AARCH64)})
    assert "RC=0" in text and "binfmt: present (qemu-arm)" in text, text


def _own_arm(runtime, hop, table):
    funcs = _text("ensurebuild.sh")
    start = funcs.index("_pad_in_runtime() {")
    end = funcs.index("\n}\n", funcs.index("pad_runtime_own_arm() {")) + 3
    body = "\n".join([
        "pad_is_wsl() { return 0; }",
        'M="$W/manifest"; %s' % ('echo {} > "$M"' if runtime else ":"),
        'export PAD_RUNTIME_MANIFEST="$M"',
        "export PAD_ROOT_HOP=%s" % hop,
        funcs[start:end],
        "pad_runtime_own_arm; echo \"RC=$? REG=$PAD_ARM_REGISTERED BOOT=$PAD_ARM_BOOT\""])
    return _run(body, table)


@needs_bash
def test_pad_runtime_puts_its_handler_back_and_says_so_once():
    text = _own_arm(True, "''", {"qemu-aarch64": ("enabled", AARCH64)})
    assert "RC=0 REG=1 BOOT=1" in text, text
    assert text.count("so it registered its own.") == 1, text
    assert "registers that handler itself every time WSL starts" in text, text
    assert CONF in _section(text, "register"), text


@needs_bash
def test_outside_pad_runtime_nothing_is_touched():
    text = _own_arm(False, "''", {"qemu-aarch64": ("enabled", AARCH64)})
    assert "RC=0 REG=0 BOOT=0" in text, text
    assert "[guest]" not in text and _section(text, "register").strip() == ""
    assert "systemd=true" in _section(text, "wsl.conf")


@needs_bash
def test_no_root_is_said_and_the_run_goes_on_to_its_own_check():
    text = _own_arm(True, "false", {"qemu-aarch64": ("enabled", AARCH64)})
    assert "RC=0 REG=0" in text, text
    assert "could not reach root to register the 32-bit ARM handler" in text


def test_the_mac_sentence_is_not_said_on_wsl():
    """PAD-Runtime is a `docker export`, so it keeps the image's /.dockerenv."""
    eb = _text("ensurebuild.sh")
    i = eb.index("This is the Mac's container")
    gate = eb[eb.rindex("if [ -f", 0, i):i]
    assert "PAD_DOCKERENV:-/.dockerenv" in gate and '"${IS_WSL:-0}" != 1' in gate


def test_pad_runtime_is_not_told_to_use_sudo_or_systemd():
    eb = _text("ensurebuild.sh")
    i = eb.index("elif _pad_in_runtime; then")
    said = [line for line in eb[i:eb.index("        else", i)].splitlines()
            if 'echo "[guest]' in line]
    assert said and any("runtimearm.sh" in line for line in said)
    assert not any("sudo" in line or "systemd" in line for line in said), said


def test_the_guest_check_and_setupcheck_both_run_it():
    eb = _text("ensurebuild.sh")
    guest = eb[eb.index("pad_ensure_guest_exec() {"):]
    assert guest.index("pad_runtime_own_arm") < guest.index("_pad_guest_probe")
    check = _text("setupcheck.sh")
    assert check.index("pad_runtime_own_arm") < check.index("entry=$(_pad_binfmt_arm)")
    assert 'echo "armreg=' in check and 'echo "armboot=' in check


def test_wsl_conf_boot_command_counts_as_set_up():
    check = _text("setupcheck.sh")
    assert re.search(r"_pad_in_runtime &&\s+grep -qs [^\n]*pad-binfmt-arm", check)


# --- PAD-2636: WSL's own handler for Windows programs ----------------------

INTEROP_LINE = ":WSLInterop:M::MZ::/init:PF"
GONE = {"WSLInterop": (None, ""), "arm": ("enabled", ARM)}


@needs_bash
def test_a_dropped_interop_entry_is_put_back():
    text = _run('bash "$RIG/runtimearm.sh" --check; echo "CHECK=$?"; '
                'bash "$RIG/runtimearm.sh"; echo "RC=$?"', GONE)
    assert "CHECK=1" in text and "RC=0" in text, text
    assert "interop: restored" in text, text
    assert _section(text, "register").strip() == INTEROP_LINE, text


@needs_bash
def test_a_disabled_interop_entry_is_switched_on_not_doubled():
    text = _run('bash "$RIG/runtimearm.sh" --interop; echo "RC=$?"; '
                'cat "$W/t/WSLInterop"',
                {"WSLInterop": ("disabled", INTEROP), "arm": ("enabled", ARM)})
    assert "interop: restored\nRC=0\n1\n" in text, text
    assert _section(text, "register").strip() == "", text
    # --interop is only that: no helper, no wsl.conf.
    assert _section(text, "sbin").strip() == "", text
    assert "systemd=true" in _section(text, "wsl.conf"), text


@needs_bash
def test_interop_that_works_or_was_switched_off_is_left_alone():
    late = dict(GONE, **{"WSLInterop-late": ("enabled", INTEROP)})
    off = "[automount]\nenabled=true\n[interop]\nEnabled = False\n"
    for table, conf in ((late, PAD_CONF), (GONE, off)):
        text = _run('bash "$RIG/runtimearm.sh" --interop; echo "RC=$?"',
                    table, conf=conf)
        assert "RC=0" in text and "interop:" not in text, text
        assert _section(text, "register").strip() == "", text


@needs_bash
def test_the_repair_says_what_it_put_back():
    text = _own_arm(True, "''", GONE)
    assert "so PAD put it back." in text, text
    assert "RC=0 REG=0" in text, text


def test_root_is_reached_without_the_handler_that_is_missing():
    """wsl.exe is a Windows program: with the entry gone the plain hop cannot
    start it, so the repair would never reach root."""
    eb = _text("ensurebuild.sh")
    hop = eb[eb.index("_pad_as_root() {"):eb.index("pad_runtime_own_arm() {")]
    assert hop.index("! pad_interop_on") < hop.index('/init "$w" "$w" -d')
    check = _text("setupcheck.sh")
    assert check.index("pad_runtime_own_arm 2>") < check.index("pad_interop_on &&")
    assert 'echo "interopreg=' in check
    with open(os.path.join(ROOT, "tools", "spike3_emu", "s3run.sh"),
              encoding="utf-8") as fh:
        s3 = fh.read()
    assert s3.index("runtimearm.sh\" --interop") < s3.index("playaudio.sh\"")


@needs_bash
def test_the_run_log_does_not_blame_sounddevice_for_it():
    text = _run('. "$RIG/padpath.sh"; pad_is_wsl() { return 0; }; '
                'pad_no_winpython_why; pad_sounddevice_hint', GONE)
    said = text.split("== register", 1)[0]
    assert "cannot start Windows programs" in said and "wsl --update" in said
    assert "sounddevice" not in said, said


# --- the Emulate tab -------------------------------------------------------

def test_the_tab_logs_what_the_setup_check_put_right():
    from pinball_decryptor.webui.tabs.emulate import runtime_arm_lines
    assert runtime_arm_lines(None) == []
    assert runtime_arm_lines({"armreg": "0", "armboot": "0"}) == []
    lines = runtime_arm_lines({"armreg": "1", "armboot": "1"})
    assert len(lines) == 2 and "registered its own" in lines[0]
    assert all(line.startswith("[emulate] ") for line in lines)
    lines = runtime_arm_lines({"interopreg": "1"})
    assert len(lines) == 1 and "PAD put it back" in lines[0]


def test_a_failed_start_says_why_in_plain_sentences():
    from pinball_decryptor.webui.tabs.emulate import start_failure_text
    guest = [" PAD-Runtime could not reach root to register the 32-bit ARM handler.",
             " the guest filesystem is there, but nothing can be STARTED",
             " inside it, so the game would die the moment it launched:",
             "   chroot: failed to run command '/bin/sh': Exec format error",
             " This kernel has no handler registered for 32-bit ARM"]
    text = start_failure_text(guest, 1)
    assert text.startswith("The emulator did not start. PAD-Runtime could not")
    assert "launched. The guest filesystem" not in text
    assert ". The guest filesystem is there" in text, text
    assert "chroot" not in text, "the indented detail stays in the log"
    assert text.endswith(" The log has the rest.") and len(text) < 400
    assert "exit 3" in start_failure_text([], 3)


def test_a_stop_or_a_crash_after_up_is_not_a_failed_start():
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "emulate.py"),
              encoding="utf-8") as fh:
        src = fh.read()
    guard = src[src.index("why = start_failure_text(guest, rc)") - 300:
                src.index("why = start_failure_text(guest, rc)")]
    for flag in ("self._up_seen", "self._last_up", "self._stopping",
                 "self._stop_asked", "self._stopped"):
        assert flag in guard, flag
    assert "self._stop_asked = True" in src
    assert "self._hint(self._start_error if not self._last_up else \"\")" in src
