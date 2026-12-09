"""One USB stick for a JJP machine kept away from home (PAD-1997).

One Update USB hot fix does everything: PAD's remote access, the machine
borrowing its security key from a PC on the network, and the custom modes
(with their version line).  The same stick with ``remove`` takes it all out
again.  Beside the hot fix the stick carries a one-page sheet for the
machine's owner and a ``PC setup`` folder that readies the PC lending the key
(remote login over Tailscale only, no sleep, the key server at sign-in).

The stick is made of the stick writers that already exist, each in its own
folder under ``hotfix``:

    hotfix/runme.sh           this file's RUNME_SH: runs the two below, logs each
    hotfix/machine/...        keysetup.write_stick: remote access + key client
    hotfix/modes/...          mkjjpmodes.py stick (custom_modes.write_stick)

Remote access goes in first, so a stick whose modes fail still leaves a
machine that can be reached and put right from the PC.
"""

import io
import os
import shutil
import tarfile
import textwrap
import time

from ...core import pad_temp
from . import keysetup

ACTIONS = ("install", "remove")
MARK = "PAD one-stick machine kit"
LOG = "padstick_install.log"
SHEET_NAME = "READ ME FIRST - the machine and its PC.txt"
PC_DIR = "PC setup"

RUNME_SH = r"""#!/bin/dash
# @MARK@ (PAD-1997), written @WHEN@ by PAD @PAD@.
# Run by the game's own scripts/hotfix.sh from the service menu's Update USB
# screen (Plus, Minus, Plus, Minus, then ENTER twice); the game reboots after.
# Scores and settings in /jjpe/perm are never touched.
ACTION=@ACTION@
SRC=$(dirname "$0")
STICK=$(dirname "$SRC")
LOG=${PAD_STICK_LOG:-/jjpe/temp/@LOG@}
say() {
    echo "$(date '+%F %T') $*" >> "$LOG"
    echo "$(date '+%F %T') $*" >> "$STICK/@LOG@" 2>/dev/null
}
part() {                                    # part <folder> <what>: one stick inside this one
    if [ ! -r "$SRC/$1/runme.sh" ]; then say "$2: not on this stick"; return 0; fi
    if dash "$SRC/$1/runme.sh"; then say "$2: done"; return 0; fi
    say "$2: FAILED (its own log on the stick says why)"; RC=1
}
RC=0
say "@MARK@: $ACTION (@VERSION@)"
case "$ACTION" in
install)
    part machine "remote access and key borrowing"
    part modes "custom modes"
    ;;
remove)
    part modes "custom modes"
    part machine "remote access and key borrowing"
    ;;
*)
    say "FAILED: unknown action $ACTION"; exit 1
    ;;
esac
[ "$RC" = 0 ] && say "ALL DONE" || say "FINISHED WITH A FAILURE (the rest was done)"
sync
exit $RC
"""

SHEET = """THE PINBALL MACHINE AND ITS PC
==============================

Leave the PC on
---------------
The machine borrows its security key (the small purple USB key) from the PC.
Keep the PC on, signed in, with the key plugged in. The PC is set to never
sleep.

If the machine says SECURITY KEY MISSING
----------------------------------------
1. Check the PC is on and signed in, with the purple key plugged in.
2. Wait a minute. The machine looks for the key again by itself, and the
   game starts when it finds it.
3. Still missing after 5 minutes? Switch the machine off and on again.
The key can only be in one place at a time. If it was lent out for a moment,
the machine gets it back by itself.

Which version is on the machine
-------------------------------
%(version)s
    %(example)s
Read that line out when asked.

Putting this stick in the machine (only when asked)
---------------------------------------------------
%(steps)s
The stick writes what it did to %(log)s on itself.

Setting up the PC (once)
------------------------
Put this stick in the PC. Open the folder "%(pc_dir)s" and double-click
"Set up this PC". Say Yes when Windows asks. When the window says ALL DONE,
it can be closed. Nothing else on the PC changes.
"""

PC_CMD = r"""@echo off
rem PAD-1997: readies this PC to lend its security key and be reached over Tailscale.
rem The first part runs as you (the key server's sign-in start); then Windows asks
rem once for the rest (remote login, firewall, power).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0pc_setup.ps1" %*
echo.
pause
"""

# The PC setup.  Plain PowerShell 5.1 (what every Windows 10/11 has).  -Check
# reports and changes nothing; -Remove undoes the remote login part.
PC_PS1 = r"""# PAD one-stick machine kit: PC setup (PAD-1997), written @WHEN@ by PAD @PAD@.
# Readies the PC that lends the pinball machine its security key:
#   - remote login (Windows OpenSSH) for the keys in authorized_keys.txt only,
#     no passwords, and only from Tailscale addresses (100.64.0.0/10)
#   - the PC never sleeps or hibernates while plugged in
#   - PAD's key server starts when you sign in
#   - says whether the purple key is shared for the machine
# -Check: only reports. -Remove: takes the remote login out again.
param([switch]$Check, [switch]$Remove, [switch]$Elevated)
$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogDir = Join-Path $env:ProgramData 'PAD'
try { New-Item -ItemType Directory -Force $LogDir | Out-Null } catch { $LogDir = $env:TEMP }
$Log = Join-Path $LogDir 'pc_setup.log'
$script:Bad = 0
function Say($t) {
    $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $t
    Write-Host $t
    try { Add-Content -Path $Log -Value $line -Encoding UTF8 } catch {}
    try { Add-Content -Path (Join-Path $Here 'pc_setup_result.txt') -Value $line -Encoding UTF8 } catch {}
}
function Ok($t) { Say ('  OK    ' + $t) }
function Todo($t) { Say ('  TODO  ' + $t); $script:Bad++ }
function IsAdmin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
$Mode = if ($Check) { 'check' } elseif ($Remove) { 'remove' } else { 'install' }
$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$RunName = 'PAD Key Server'
$RuleName = 'PAD remote login (Tailscale only)'
$Tailnet = '100.64.0.0/10'
$KeysFile = Join-Path $Here 'authorized_keys.txt'

function Find-PadApp {
    # PAD's install folder, from its uninstall entry (per user, then per machine)
    foreach ($root in 'HKCU:', 'HKLM:', 'HKLM:\SOFTWARE\WOW6432Node') {
        $u = Join-Path $root 'Software\Microsoft\Windows\CurrentVersion\Uninstall'
        if ($root -like '*WOW6432Node') { $u = Join-Path $root 'Microsoft\Windows\CurrentVersion\Uninstall' }
        if (-not (Test-Path $u)) { continue }
        foreach ($k in Get-ChildItem $u -ErrorAction SilentlyContinue) {
            $p = Get-ItemProperty $k.PSPath -ErrorAction SilentlyContinue
            if ($p.DisplayName -like 'Pinball Asset Decryptor*' -and $p.InstallLocation) {
                return $p.InstallLocation.TrimEnd('\')
            }
        }
    }
    return $null
}

function Step-User {
    # the part that is yours, not the computer's: runs before Windows asks for admin
    Say ('PAD PC setup (' + $Mode + ') as ' + $env:USERNAME + ' on ' + $env:COMPUTERNAME)
    $ts = Get-Command tailscale.exe -ErrorAction SilentlyContinue
    $tsExe = if ($ts) { $ts.Source } else { Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe' }
    if (Test-Path $tsExe) {
        $ip = (& $tsExe ip -4 2>$null | Select-Object -First 1)
        if ($ip) { Ok ('Tailscale is on: this PC is ' + $ip) } else { Todo 'Tailscale is installed but not signed in' }
    } else { Todo 'Tailscale is not installed on this PC' }
    $cur = (Get-ItemProperty $RunKey -ErrorAction SilentlyContinue).$RunName
    if ($cur) { Ok 'the key server starts when you sign in' }
    elseif ($Mode -eq 'install') {
        $app = Find-PadApp
        $pyw = if ($app) { Join-Path $app 'Pinball Asset Decryptor.pyw' } else { $null }
        $exe = if ($app) { Join-Path $app 'python\pythonw.exe' } else { $null }
        if ($pyw -and (Test-Path $pyw) -and (Test-Path $exe)) {
            Set-ItemProperty $RunKey -Name $RunName -Value ('"{0}" "{1}" --key-server --hidden' -f $exe, $pyw)
            Ok 'the key server now starts when you sign in'
        } else { Todo 'PAD is not installed here: install it, open its Key Server and tick Start with Windows' }
    } else { Todo 'the key server does not start when you sign in' }
    $u = Get-Command usbipd.exe -ErrorAction SilentlyContinue
    if ($u) {
        $key = (& $u.Source list 2>$null) | Where-Object { $_ -match '0529:0001' }
        if (-not $key) { Todo 'the purple key is not plugged into this PC' }
        elseif ($key -match 'Shared|Attached') { Ok 'the purple key is plugged in and shared' }
        else { Todo 'the purple key is plugged in but not shared: open PAD Key Server and pick the game' }
    } else { Todo 'usbipd is not installed (PAD Key Server installs it)' }
}

function Set-SshdOption($text, $name, $value) {
    # the option before the first Match block (an option after it only counts inside it)
    $lines = [System.Collections.Generic.List[string]]($text -split "`r?`n")
    for ($i = $lines.Count - 1; $i -ge 0; $i--) {
        if ($lines[$i] -match ('^\s*#?\s*' + $name + '\s')) { $lines.RemoveAt($i) }
    }
    $at = 0
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match '^\s*Match\s') { $at = $i; break }; $at = $i + 1 }
    $lines.Insert($at, ($name + ' ' + $value))
    return ($lines -join "`r`n")
}

function Step-Admin {
    $cfgDir = Join-Path $env:ProgramData 'ssh'
    $cfg = Join-Path $cfgDir 'sshd_config'
    $admKeys = Join-Path $cfgDir 'administrators_authorized_keys'
    $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server*' | Select-Object -First 1
    if ($Mode -eq 'check') {
        if ($cap.State -eq 'Installed') { Ok 'Windows OpenSSH Server is installed' } else { Todo 'Windows OpenSSH Server is not installed' }
        $svc = Get-Service sshd -ErrorAction SilentlyContinue
        if ($svc -and $svc.StartType -eq 'Automatic') { Ok 'remote login starts with Windows' } else { Todo 'remote login does not start with Windows' }
        if ((Test-Path $cfg) -and (Select-String -Path $cfg -Pattern '^\s*PasswordAuthentication\s+no' -Quiet)) { Ok 'passwords are refused' } else { Todo 'passwords are not refused' }
        $r = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
        if ($r) { Ok 'the firewall lets remote login in from Tailscale only' } else { Todo 'no firewall rule for remote login over Tailscale' }
    } elseif ($Mode -eq 'remove') {
        Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        $svc = Get-Service sshd -ErrorAction SilentlyContinue
        if ($svc) { Stop-Service sshd -ErrorAction SilentlyContinue; Set-Service sshd -StartupType Disabled }
        if ((Test-Path $admKeys) -and (Test-Path $KeysFile)) {
            $ours = Get-Content $KeysFile | Where-Object { $_.Trim() }
            Get-Content $admKeys | Where-Object { $ours -notcontains $_ } | Set-Content $admKeys -Encoding ASCII
        }
        Ok 'remote login is off, and its firewall rule is gone'
    } else {
        if ($cap.State -ne 'Installed') {
            Say '  ...   installing Windows OpenSSH Server (a few minutes)'
            Add-WindowsCapability -Online -Name $cap.Name | Out-Null
        }
        Ok 'Windows OpenSSH Server is installed'
        if (-not (Test-Path $cfg)) { Start-Service sshd; Stop-Service sshd }    # its first start writes the config
        $text = Get-Content $cfg -Raw
        foreach ($o in @(@('PasswordAuthentication', 'no'), @('KbdInteractiveAuthentication', 'no'), @('PubkeyAuthentication', 'yes'))) {
            $text = Set-SshdOption $text $o[0] $o[1]
        }
        Set-Content -Path $cfg -Value $text -Encoding ASCII
        Ok 'passwords are refused: only the keys on this stick get in'
        $want = Get-Content $KeysFile | Where-Object { $_.Trim() }
        $have = if (Test-Path $admKeys) { Get-Content $admKeys } else { @() }
        ($have + ($want | Where-Object { $have -notcontains $_ })) | Set-Content $admKeys -Encoding ASCII
        & icacls.exe $admKeys /inheritance:r /grant 'Administrators:F' /grant 'SYSTEM:F' | Out-Null
        $userKeys = Join-Path $env:USERPROFILE '.ssh\authorized_keys'
        New-Item -ItemType Directory -Force (Split-Path $userKeys) | Out-Null
        $have = if (Test-Path $userKeys) { Get-Content $userKeys } else { @() }
        ($have + ($want | Where-Object { $have -notcontains $_ })) | Set-Content $userKeys -Encoding ASCII
        Ok ('{0} key(s) may log in as {1}' -f @($want).Count, $env:USERNAME)
        Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue | Disable-NetFirewallRule
        Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort 22 -RemoteAddress $Tailnet -Action Allow -Profile Any | Out-Null
        Ok 'the firewall lets remote login in from Tailscale only'
        Set-Service sshd -StartupType Automatic
        Restart-Service sshd
        Ok 'remote login is running and starts with Windows'
        & powercfg.exe /change standby-timeout-ac 0
        & powercfg.exe /change hibernate-timeout-ac 0
        Ok 'the PC never sleeps or hibernates while plugged in'
    }
    $auto = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon' -ErrorAction SilentlyContinue).AutoAdminLogon
    if ($auto -ne '1') { Say '  NOTE  after Windows restarts (updates), the key server is back once someone signs in' }
}

try {
    if (-not $Elevated) {
        Step-User
        if (IsAdmin) { Step-Admin }
        elseif ($Mode -eq 'check') { Say '  NOTE  run as administrator to check remote login too' }
        else {
            Say 'Windows now asks to make changes: say Yes.'
            $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $MyInvocation.MyCommand.Path + '"'), '-Elevated')
            if ($Remove) { $a += '-Remove' }
            $p = Start-Process powershell.exe -Verb RunAs -ArgumentList $a -Wait -PassThru
            if ($p.ExitCode -ne 0) { $script:Bad++ }
        }
    } else {
        Step-Admin
        exit $script:Bad
    }
} catch {
    Say ('  FAILED ' + $_.Exception.Message)
    $script:Bad++
    if ($Elevated) { exit 1 }
}
if ($script:Bad -eq 0) { Say 'ALL DONE' } else { Say ('DONE, with {0} thing(s) still to do (listed above)' -f $script:Bad) }
"""


def _wrap_steps():
    return "\n".join(textwrap.fill(t, 76, initial_indent="%d. " % i, subsequent_indent="   ")
                     for i, t in enumerate(keysetup.STEPS, 1))


def sheet(label, example):
    """The one-page sheet for the machine's owner (no names: it goes in the post)."""
    version = textwrap.fill(
        "Leave the machine in attract mode (no game running). About every minute it shows the %s high "
        "scores. The small grey line at the bottom of that screen is the version, for example:" % label, 76)
    return SHEET % {"version": version, "example": example, "steps": _wrap_steps(), "log": LOG, "pc_dir": PC_DIR}


def _pad_version():
    try:
        from ... import __version__
        return __version__
    except Exception:                                      # noqa: BLE001
        return ""


def _writer_keys(public_keys=None):
    """The keys that may log in to the PC: PAD's own key on this PC, plus its user's ~/.ssh/id_*.pub."""
    lines = []
    if public_keys is None:
        public_keys = keysetup._public_keys()
    lines += [ln.strip() for ln in (public_keys or "").splitlines() if ln.strip()]
    d = os.path.join(os.path.expanduser("~"), ".ssh")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else ():
        if n.startswith("id_") and n.endswith(".pub"):
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    lines += [ln.strip() for ln in f if ln.strip().startswith(("ssh-", "ecdsa-"))]
            except OSError:
                pass
    seen, out = set(), []
    for ln in lines:
        k = " ".join(ln.split()[:2])
        if k not in seen:
            seen.add(k)
            out.append(ln)
    return out


def _label(label):
    """What the modes are called on the machine (the start menu's game type), for the sheet."""
    from . import custom_modes
    try:
        return custom_modes.mk().content_version(custom_modes.title_dir(label), "")["label"]
    except Exception:                                      # noqa: BLE001 - only the sheet's wording rides on it
        return "custom modes"


def _modes_part(label, action, so, into):
    """custom_modes.write_stick into a scratch folder -> (ok, lines, version line)."""
    from . import custom_modes
    ok, lines = custom_modes.write_stick(label, into, action, so)
    vline = ""
    for ln in lines:
        if ln.startswith("version: "):
            vline = ln[len("version: "):]
    return ok, lines, vline


def write_stick(out, label, action="install", so="", server="", public_keys=None, pc_setup=True):
    """Write the one stick at *out* for *label*'s modes.  -> (ok, lines).  An existing hot fix of
    ours is replaced; anyone else's refuses."""
    from . import custom_modes
    if action not in ACTIONS:
        return False, ["refused: unknown action %r" % action]
    if custom_modes.hotfix_on(out) == "other":
        return False, ["refused: %s already has a hot fix that is not one of PAD's - use another stick, "
                       "or delete its hotfix folder first" % out]
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pad = _pad_version()
    scratch = pad_temp.mkdtemp(prefix="pad_jjp_machinestick_")
    try:
        mdir, kdir = os.path.join(scratch, "m"), os.path.join(scratch, "k")
        os.makedirs(mdir)
        os.makedirs(kdir)
        ok, lines, vline = _modes_part(label, action, so, mdir)
        if not ok:
            return False, lines
        ok, klines = keysetup.write_stick(kdir, action, server, public_keys)
        if not ok:
            return False, klines
        hot = os.path.join(out, "hotfix")
        shutil.rmtree(hot, ignore_errors=True)
        os.makedirs(hot)
        shutil.move(os.path.join(kdir, "hotfix"), os.path.join(hot, "machine"))
        shutil.move(os.path.join(mdir, "hotfix"), os.path.join(hot, "modes"))
        text = RUNME_SH
        for k, v in (("@MARK@", MARK), ("@WHEN@", when), ("@PAD@", pad or "?"), ("@ACTION@", action),
                     ("@LOG@", LOG), ("@VERSION@", (vline or "remove").replace("'", "").replace('"', ""))):
            text = text.replace(k, v)
        with open(os.path.join(hot, "runme.sh"), "wb") as f:
            f.write(text.encode())
        for old in (keysetup.README_NAME, "PADMODES_README.txt"):
            try:
                os.remove(os.path.join(out, old))
            except OSError:
                pass
        if pc_setup and action == "install":
            with open(os.path.join(out, SHEET_NAME), "wb") as f:
                f.write(sheet(_label(label), vline or "(the version line)").replace("\n", "\r\n").encode())
            write_pc_setup(os.path.join(out, PC_DIR), public_keys, when, pad)
        return True, lines + klines + ["wrote %s: %s%s" % (
            hot, "everything for the machine in one hot fix" if action == "install"
            else "take PAD's remote access, key borrowing and custom modes out again",
            " (%s)" % vline if vline else "")]
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def write_pc_setup(folder, public_keys=None, when=None, pad=None):
    """The PC setup folder: a double-click .cmd, its PowerShell, and the keys that may log in."""
    when = when or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pad = pad if pad is not None else _pad_version()
    keys = _writer_keys(public_keys)
    if not keys:
        raise ValueError("this PC has no key to log in with")
    os.makedirs(folder, exist_ok=True)
    ps1 = PC_PS1.replace("@WHEN@", when).replace("@PAD@", pad or "?")
    with open(os.path.join(folder, "pc_setup.ps1"), "wb") as f:
        f.write(b"\xef\xbb\xbf" + ps1.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    with open(os.path.join(folder, "Set up this PC.cmd"), "wb") as f:
        f.write(PC_CMD.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii"))
    with open(os.path.join(folder, "Check this PC.cmd"), "wb") as f:
        f.write(PC_CMD.replace("%*", "-Check %*").replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii"))
    with open(os.path.join(folder, "authorized_keys.txt"), "wb") as f:
        f.write(("\r\n".join(keys) + "\r\n").encode("ascii", "replace"))
    return folder


# ------------------------------------------------------------ over the network
WORK = "/tmp/pad_machinestick"
NETWORK_SH = """set -u
rm -rf %(work)s && mkdir -p %(work)s && tar -xf - -C %(work)s || { echo "could not unpack on the machine"; exit 1; }
J=/jjpe/gen1
[ -f $J/setenv.sh ] || { echo "this is not a Jersey Jack machine"; exit 1; }
JJPEDIR=$J dash %(work)s/hotfix/runme.sh
rc=$?
tail -n 2 /jjpe/temp/%(log)s 2>/dev/null
rm -rf %(work)s
exit $rc
"""


def _tar(folder):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        tar.add(folder, arcname="hotfix")
    return buf.getvalue()


def modes_over_network(address, label, action="install", so="", log=None, connect=None, restart=True):
    """Put *label*'s modes on the machine at *address* over PAD's remote access (the modes part of
    the stick, run the same way), then restart its game.  -> (ok, text)."""
    from ...core import remote_send
    scratch = pad_temp.mkdtemp(prefix="pad_jjp_modesnet_")
    try:
        ok, lines, vline = _modes_part(label, action, so, scratch)
        if not ok:
            return False, lines[-1].replace("refused: ", "")
        data = _tar(os.path.join(scratch, "hotfix"))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    try:
        machine = (connect or remote_send.connect)(address, log)
    except remote_send.SendError as e:
        return False, str(e)
    try:
        rc, out = machine.sh(NETWORK_SH % {"work": WORK, "log": "padmodes_install.log"},
                             stdin=data, timeout=300, check=False)
        said = (out or "").strip().splitlines()
        if rc != 0:
            return False, (said[-1].split("FAILED: ")[-1] if said else "The machine refused it.")
        if restart:
            machine.restart_game()
    except remote_send.SendError as e:
        return False, str(e)
    finally:
        try:
            machine.close()
        except Exception:                                  # noqa: BLE001
            pass
    replaced = next((ln.split("replaces: ", 1)[1] for ln in said if "replaces: " in ln), "")
    return True, ("The machine has %s now%s." % (vline or "the modes", ", in place of " + replaced if replaced else "")
                  if action == "install" else "The custom modes are off the machine.")
