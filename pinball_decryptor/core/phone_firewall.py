"""Whether Windows' firewall lets a phone reach the phone page (PAD-2292), and letting it.

Windows asks by itself the first time the page's server starts. Someone who said no, or never saw the question, has a
page no phone can open and nothing that says why: this looks (no rights needed) and, when asked, adds one rule for
the page's port, for devices on the same network only (one administrator prompt)."""

import base64
import json
import os
import subprocess
import sys

RULE = "PAD phone page"
_PUBLIC = 4
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: a Windows network marked Public takes no such rule
PUBLIC = ("Windows has this network set as Public, so it keeps phones out. If this is your home network, open "
          "Windows Settings, Network & internet, your connection, and pick Private network.")
CLOSED = "Windows' firewall keeps phones from opening the page."


def program():
    """The program Windows' rules name: this process's own file (a venv's python.exe only starts another)."""
    if sys.platform != "win32":
        return sys.executable
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetModuleFileNameW(None, buf, len(buf))
    return buf.value if n else sys.executable


def _quoted(text):
    return "'%s'" % text.replace("'", "''").replace("\u2019", "\u2019\u2019")


def _names(programs):
    """A PowerShell list of them, each once."""
    return ", ".join(_quoted(p) for p in {os.path.normpath(p).lower(): p for p in programs}.values())


def look_script(exe, *more):
    """PowerShell that prints ``{"profiles", "enabled", "own", "allow", "block"}``: the kinds of network this computer
    is on now, whether the firewall is on there, and the rules for the page. ``allow`` takes a rule for every one of the programs (*more*: PAD in the
    tray, which serves the page while PAD is closed), ``block`` is one for any. It only reads."""
    return ("$ErrorActionPreference = 'Stop'\n"
            "$f = New-Object -ComObject HNetCfg.FwPolicy2\n"
            "$now = $f.CurrentProfileTypes\n"
            "$on = $false\n"
            "foreach ($t in 1, 2, 4) { if (($now -band $t) -and $f.FirewallEnabled($t)) { $on = $true } }\n"
            "$who = @(%s)\n"
            "$own = $false; $may = @{}; $block = $false\n"
            "foreach ($r in $f.Rules) {\n"
            "  if (-not $r.Enabled -or $r.Direction -ne 1 -or -not ($r.Profiles -band $now)) { continue }\n"
            "  if ($r.Name -eq %s) { $own = $true }\n"
            "  elseif ($who -contains $r.ApplicationName -and ($r.Protocol -eq 6 -or $r.Protocol -eq 256)) {\n"
            "    if ($r.Action -eq 1) { $may[$r.ApplicationName.ToLower()] = 1 } else { $block = $true }\n"
            "  }\n"
            "}\n"
            "@{profiles = $now; enabled = $on; own = $own; allow = ($may.Count -eq $who.Count); block = $block} | ConvertTo-Json -Compress\n"
            % (_names((exe,) + more), _quoted(RULE)))


def open_script(exe, port, *more):
    """What the administrator prompt runs: these programs' own "blocked" answers off, the page's one rule on."""
    return ("$ErrorActionPreference = 'Stop'\n"
            "$f = New-Object -ComObject HNetCfg.FwPolicy2\n"
            "foreach ($r in $f.Rules) {\n"
            "  if ($r.Enabled -and $r.Direction -eq 1 -and $r.Action -eq 0 -and @(%s) -contains $r.ApplicationName) "
            "{ $r.Enabled = $false }\n"
            "}\n"
            "netsh advfirewall firewall delete rule name=%s | Out-Null\n"
            "netsh advfirewall firewall add rule name=%s dir=in action=allow protocol=TCP localport=%d "
            "remoteip=localsubnet profile=private,domain | Out-Null\n"
            "exit $LASTEXITCODE\n" % (_names((exe,) + more), _quoted(RULE), _quoted(RULE), int(port)))


def _encoded(script):
    return base64.b64encode(script.encode("utf-16-le")).decode()


def open_command(exe, port, *more):
    ps = ("$p = Start-Process -FilePath powershell.exe -ArgumentList "
          "'-NoProfile','-NonInteractive','-EncodedCommand','%s' -Verb RunAs -WindowStyle Hidden -Wait -PassThru; "
          "exit $p.ExitCode" % _encoded(open_script(exe, port, *more)))
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]


def verdict(look):
    """``(text, can_open)`` from :func:`look_script`'s answer; ('', False) when phones get through."""
    if not look.get("enabled"):
        return "", False
    if look.get("block"):
        # a block wins over every rule that allows
        return (PUBLIC, False) if look.get("profiles") == _PUBLIC else (CLOSED, True)
    if look.get("own") or look.get("allow"):
        return "", False
    return (PUBLIC, False) if look.get("profiles") == _PUBLIC else (CLOSED, True)


def _run(args, timeout):
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=_FLAGS,
                          stdin=subprocess.DEVNULL)


def check(run=_run, more=()):
    """:func:`verdict` for this computer, for this program and *more*. Nothing to say anywhere but Windows, or when Windows doesn't answer."""
    if sys.platform != "win32":
        return "", False
    try:
        got = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                   _encoded(look_script(program(), *more))], 60)
        return verdict(json.loads(got.stdout.decode("utf-8", "replace")))
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return "", False


def let_in(port, run=_run, more=()):
    """Ask Windows for the rule (the administrator prompt). True when it went on."""
    try:
        return run(open_command(program(), port, *more), 300).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
