<#
.SYNOPSIS
    Per-manufacturer prerequisite installer for Pinball Asset Decryptor.

.DESCRIPTION
    Each manufacturer plugin needs a different set of host- or WSL-side
    tools.  Pick the manufacturers you actually plan to use; this script
    installs only the union of tools those plugins need.

    Tool layout:
      - WSL-side  (apt inside Ubuntu): partclone, debugfs, gpg-in-WSL,
        xorriso, pigz, zstd, ffmpeg-in-WSL, etc.
      - Host-side (winget on Windows): GnuPG (gpg.exe), ffmpeg
        (Spooky uses these directly; BOF and JJP use WSL versions
        through the executor).

    Safe to re-run: anything already present is skipped.

.NOTES
    Must run as Administrator (WSL install + admin-scope winget).
#>
param(
    # Install Missing passes a temp-file path; writing it is this script's
    # first act, so the app can tell a PowerShell that never got this far
    # (blank window on hotel Wi-Fi, PAD-327) from one that is running.
    [string]$StartedMarker = "",
    # Set up WSL2 itself and nothing else: no Ubuntu, no packages, no menu
    # (PAD-1103).  The app brings its own Linux (PAD-Runtime), so on a new PC
    # the one thing it cannot do for itself is switch WSL on - which needs an
    # administrator and usually a restart.  The Windows installer runs this
    # (its "Set up WSL2" task), and so does Install Missing when WSL is off.
    # Exit codes: 0 ready now, 3010 ready after a Windows restart, 2
    # virtualization off in the firmware, 1 not installed.
    [switch]$WslOnly,
    # No "press Enter" at the end of a run that worked: the Windows installer
    # waits on this window, and a prompt there would hold its Finish page.
    # A run that FAILED still waits, so its reason can be read.
    [switch]$Unattended
)
if ($StartedMarker) {
    try { Set-Content -LiteralPath $StartedMarker -Value $PID -ErrorAction Stop } catch {}
}

# --- Console encoding ----------------------------------------------------
# winget emits its progress bars as UTF-8 box characters (U+2588, U+2592).
# PowerShell 5.1 defaults to OEM/Windows-1252 for [Console]::OutputEncoding,
# which renders those characters as mojibake (the "ΓûêΓûê" garbage).
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

# wsl.exe defaults to UTF-16LE output, which when captured by PowerShell
# turns "Ubuntu" into "U\0b\0u\0n\0t\0u\0" and breaks every -match check.
# WSL_UTF8=1 makes wsl.exe emit UTF-8 instead.  We also defensively strip
# nulls below in Get-WslInstallPlan for older wsl.exe builds that ignore
# the env var.
$env:WSL_UTF8 = "1"

# --- Require admin -------------------------------------------------------
$currentPrincipal = New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $currentPrincipal.IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "This script must be run as Administrator." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

$ErrorActionPreference = "Continue"
$needsReboot = $false
$results = @()


# --- Refresh-PATH helper -------------------------------------------------
# winget edits the persistent Machine/User PATH but the current process
# keeps its inherited copy.  Without this the post-install probe always
# fails ("[SKIP] (verify in new shell)") even when the install succeeded.
function Update-SessionPath {
    $machinePath = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath    = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = ($machinePath, $userPath | Where-Object { $_ }) -join ";"
}

# --- Finding a Windows-side tool -----------------------------------------
# The ffmpeg family only takes a single-dash -version: `ffplay --version`
# exits 1 on a perfectly good install.  Probing with the double dash meant
# this script could never see ffmpeg, so a PC whose winget failed read
# [MISSING] for ever, even after a correct install by hand (PAD-2818).
# The folders are the ones the app itself searches (core/audio.py
# _ffmpeg_candidates); keep the two in step.
function Get-FfmpegFolders {
    $dirs = @()
    if ($env:LOCALAPPDATA) {
        $dirs += Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages\*ffmpeg*\*\bin"
        $dirs += Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links"
    }
    if ($env:USERPROFILE) { $dirs += Join-Path $env:USERPROFILE "scoop\shims" }
    $choco = $env:ChocolateyInstall
    if (-not $choco) { $choco = "C:\ProgramData\chocolatey" }
    $dirs += Join-Path $choco "bin"
    foreach ($base in @($env:LOCALAPPDATA, $env:ProgramFiles, ${env:ProgramFiles(x86)}, "C:\")) {
        if (-not $base) { continue }
        # The download unpacks to ffmpeg-<version>-full_build\bin, often
        # inside another folder of the user's own.
        $dirs += Join-Path $base "ffmpeg*\bin"
        $dirs += Join-Path $base "ffmpeg*\ffmpeg*\bin"
    }
    return $dirs
}

function Find-HostTool($Cmd) {
    $family = @("ffmpeg", "ffplay", "ffprobe") -contains $Cmd
    $flag = "--version"
    if ($family) { $flag = "-version" }
    $found = @(Get-Command $Cmd -CommandType Application -ErrorAction SilentlyContinue |
        ForEach-Object { $_.Path })
    if ($family) {
        foreach ($dir in Get-FfmpegFolders) {
            $found += @(Get-Item -Path (Join-Path $dir "$Cmd.exe") -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName })
        }
    }
    foreach ($exe in $found) {
        try {
            & $exe $flag 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { return $exe }
        } catch {}
    }
    return $null
}

# The ffmpeg that ships inside the installed app (imageio-ffmpeg).
function Find-AppFfmpeg {
    $pattern = Join-Path $PSScriptRoot "python\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg*.exe"
    foreach ($f in @(Get-Item -Path $pattern -ErrorAction SilentlyContinue)) {
        try {
            & $f.FullName -version 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { return $f.FullName }
        } catch {}
    }
    return $null
}

# Said when winget could not install a tool.  PAD's own ffmpeg does all but
# Auto-name music, so an app that has it is not missing ffmpeg.
function Write-HostToolFailed($P) {
    $own = $null
    if ($P.command -eq "ffmpeg") { $own = Find-AppFfmpeg }
    if ($own) {
        Write-Host "  PAD has its own ffmpeg, so you don't need to install one." -ForegroundColor Green
        Write-Host "  Only Auto-name music needs the full build. To add it by hand:" -ForegroundColor Gray
    } else {
        Write-Host ("  To install {0} by hand:" -f $P.label) -ForegroundColor Yellow
    }
    Write-Host ("    Download: {0}" -f $P.manualUrl) -ForegroundColor Gray
    if ($P.command -eq "ffmpeg") {
        Write-Host "    Unpack it into C:\ffmpeg, then close PAD and open it again." -ForegroundColor Gray
    }
    if ($own) { Write-OK "ffmpeg (PAD's own copy)" } else { Write-FAIL $P.label }
}

# --- WSL "do we have an apt-based distro?" helper -----------------------
# Capability-based detection: instead of parsing 'wsl --list' (whose
# UTF-16LE output is fragile in PowerShell 5.1) and matching a distro
# name (whose exact spelling varies — Ubuntu, Ubuntu-22.04, Debian...),
# we directly test the ONE thing every WSL package install needs:
# the ability to run 'apt-get' as root inside the default distro.
function Test-WslHasApt {
    if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) {
        return $false
    }
    try {
        & wsl @script:PadWslArgs -u root -- bash -c "command -v apt-get >/dev/null 2>&1" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

# --- Which distro do our probes actually run in, and is it WSL 2? --------
# `wsl --status` exits 0 on a machine whose only distro is WSL 1, and
# losetup is present in WSL 1's util-linux like anywhere else - so on such
# a machine this installer used to report [OK] WSL2, [OK] Ubuntu and [OK]
# util-linux while the app's own strip stayed red, because a WSL 1 distro
# owns no loop devices.  A user bounced between the two for a whole
# support round-trip (PAD-73).  Read the VERSION column instead.
#
# `wsl -l -v` marks the default distro with * and puts the version last:
#     NAME      STATE      VERSION
#   * Ubuntu    Running    2
# The header is localized, so nothing here reads it; the * line is split
# from the right so a distro name with spaces survives.  NULs are stripped
# for the same reason Get-WslInstallPlan strips them - wsl.exe builds older
# than 0.64 ignore WSL_UTF8 and answer in UTF-16LE.
# --- Is ANY distro registered? -------------------------------------------
# Answered from the registry by wslservice, so it says nothing about whether
# that distro can still START - which is exactly the pair of facts that
# matters here: registered but dead is a state where installing packages is
# impossible and "no distro yet" is the wrong story to tell (PAD-113).
function Get-WslRegisteredDistros {
    if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { return @() }
    $out = ""
    try {
        $out = ((& wsl -l -q 2>&1 | Out-String) -replace "`0", "")
    } catch { return @() }
    return @($out -split "`r?`n" |
             ForEach-Object { $_.Trim() } |
             Where-Object { $_ -and ($_ -notmatch '^Windows Subsystem') })
}

# $Want names a distro to look up instead of the default - which is what this
# installer passes once the app's own runtime is installed, because that is
# where its checks run and a verdict about the DEFAULT distro would be a
# verdict about a Linux nothing in this app touches.
function Get-WslDefaultDistro($Want) {
    if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { return $null }
    $out = ""
    try {
        $out = ((& wsl -l -v 2>&1 | Out-String) -replace "`0", "")
    } catch { return $null }
    foreach ($line in ($out -split "`r?`n")) {
        if ($Want) {
            # Any row, starred or not; the marker is stripped before the name
            # is compared so the default distro can also be the named one.
            if ($line -match '^\s*\*?\s*(.+?)\s+\S+\s+(\d+)\s*$' -and
                $Matches[1].Trim() -eq $Want) {
                return @{ Name = $Matches[1].Trim(); Version = [int]$Matches[2] }
            }
        } elseif ($line -match '^\s*\*\s*(.+?)\s+\S+\s+(\d+)\s*$') {
            return @{ Name = $Matches[1].Trim(); Version = [int]$Matches[2] }
        }
    }
    return $null
}

# --- WHICH LINUX IS THE APP ACTUALLY USING? ------------------------------
# The app ships its own WSL distro now (PAD-Runtime: a rootfs we build, pin
# by SHA-256 and import, see pinball_decryptor/core/runtime.py), and when it
# is installed EVERY command the app sends into Linux goes there - the
# emulator rigs, the extract pipelines, the write pipelines, all of it.
#
# So this installer has to go there too.  Probing the machine's DEFAULT
# distro while the app uses ours is how a user ends up staring at a column of
# red beside an app that works perfectly, being told to apt-get install tools
# he already has - and, worse, installing them into a Linux nothing runs in.
#
# Detected by asking the distro to describe itself rather than by trusting
# the name: a distro someone else called PAD-Runtime is not ours, and the
# manifest is the same file the app reads to decide the very same question.
# ★ AND THE VERSION HAS TO MATCH, not merely be present.
#
# The app REFUSES a runtime whose stamp is not the number it expects:
# runtime.wsl_distro() answers None and every command goes to the machine's
# default distro instead. This asked only "is there a runtime_version field at
# all", so on an updating machine - which is every machine that had the runtime
# before this app version - the two disagreed: the app ran in the user's own
# distro while this installed apt packages into PAD-Runtime. The user presses
# the thing that is supposed to fix their setup, waits, and the red rows stay
# red because the tools went to a Linux nothing runs in. That is the exact
# failure this whole routing effort exists to end, arriving through the
# installer instead of the app.
#
# MUST MATCH pinball_decryptor/core/runtime.py RUNTIME_VERSION.
# tests/test_installer.py fails if the two ever drift.
$script:PadRuntimeVersion = 6

function Get-PadRuntimeDistro {
    if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { return $null }
    $name = "PAD-Runtime"
    if ((Get-WslRegisteredDistros) -notcontains $name) { return $null }
    $out = ""
    try {
        $out = ((& wsl -d $name -u root -- bash -c "cat /etc/pad-runtime.json" 2>&1 |
                 Out-String) -replace "`0", "")
    } catch { return $null }
    if ($out -match '"runtime_version"\s*:\s*(\d+)') {
        if ([int]$Matches[1] -eq $script:PadRuntimeVersion) { return $name }
    }
    return $null
}

$script:PadDistro  = Get-PadRuntimeDistro
#: Splatted into every `wsl` call that runs a command: empty on a machine
#: without our runtime, so those machines behave exactly as they always have.
$script:PadWslArgs = if ($script:PadDistro) { @("-d", $script:PadDistro) } else { @() }

# --- wsl --install capability probe --------------------------------------
# Older inbox wsl.exe builds (pre-Store WSL) reject options they don't
# know by printing usage and exiting -1 WITHOUT installing anything, so
# hardcoding --no-launch turned the whole Ubuntu install into a silent
# no-op on those machines (PAD-19: summary showed "wsl --install exit -1"
# while WSL2 itself reported OK).  Build the argument list from the flags
# THIS machine's wsl.exe actually advertises in its own help text.
# --- Which Ubuntu this installs ------------------------------------------
# THE RELEASE THE APP IS TESTED AGAINST, spelled the way wsl.exe wants it.
#
# This used to be plain "Ubuntu", which is the TRACKING name: it installs
# whichever LTS is current that month.  So this installer put new machines on
# one release while every piece of advice the app gives names another - the
# app's own hints (core/prereqs.py KNOWN_GOOD_DISTRO), and the rig's
# cross-release package fetch, which downloads from exactly one suite
# (setupfix.sh PAD_KNOWN_GOOD_DISTRO / PAD_FALLBACK_SUITE).  One release, one
# spelling, everywhere; tests/test_emulate_tab.py keeps the copies together.
#
# The plain name stays as the FALLBACK, and it earns its place twice: a
# machine whose Store has no entry for this exact release still gets a distro,
# and a machine where this exact name is already registered - the dead-distro
# case this script reports just above - is not handed "already exists" and
# left with nothing.
$PadKnownGoodDistro = "Ubuntu-24.04"

# --- WHICH NAMES DOES *THIS* wsl.exe ACCEPT? -----------------------------
# The pin above is a name, and a name is only installable if the machine's own
# wsl.exe has it in its catalogue.  An inbox (pre-Store) wsl.exe carries an
# older catalogue -- Ubuntu, Debian, Ubuntu-18.04/20.04/22.04 and no 24.04 --
# and it validates -d BEFORE it enables anything, so on such a machine
# `--install -d Ubuntu-24.04` installs nothing at all and says:
#
#     Invalid distribution name: 'Ubuntu-24.04'.
#     To get a list of valid distributions, use 'wsl --list --online'.
#     The parameter is incorrect.
#
# which is the PAD-164 report.  So ask the machine for its catalogue first --
# the very command wsl.exe's own error names -- and install a name that is in
# it.  An unanswerable catalogue (no network, WSL not enabled far enough to
# query) means "don't know", never "not offered": the pin is kept and the
# retry ladder at the call site takes over.
function Get-WslOnlineDistros {
    if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { return @() }
    $out = ""
    try {
        # Strip NULs: older wsl.exe ignores WSL_UTF8 and emits UTF-16LE.
        $out = ((& wsl --list --online 2>&1 | Out-String) -replace "`0", "")
    } catch { return @() }
    if ($LASTEXITCODE -ne 0) { return @() }
    # NAME is the first column, separated from FRIENDLY NAME by run-on spaces.
    # The two preamble sentences have single spaces, so they cannot match; the
    # header row can (its titles are localized), which is harmless - a name
    # is only ever USED below if it looks like an Ubuntu release.
    return @($out -split "`r?`n" |
             ForEach-Object {
                 if ($_ -match '^\s*([A-Za-z][A-Za-z0-9._\-]*)\s\s+\S') {
                     $Matches[1]
                 }
             })
}

# The pin when the machine offers it (PAD-114: one release, one spelling,
# everywhere), and otherwise the newest Ubuntu release it does offer - a
# deterministic name, unlike the tracking name, and still an apt distro, which
# is all the app actually requires of it.
function Select-WslInstallDistro($Online) {
    if ($null -eq $Online) { $Online = Get-WslOnlineDistros }
    if (@($Online).Count -eq 0)             { return $PadKnownGoodDistro }
    if (@($Online) -contains $PadKnownGoodDistro) { return $PadKnownGoodDistro }
    $releases = @(@($Online) |
                  Where-Object { $_ -match '^Ubuntu-\d+\.\d+$' } |
                  Sort-Object { [version]($_ -replace '^Ubuntu-', '') } -Descending)
    if ($releases.Count -gt 0)              { return $releases[0] }
    if (@($Online) -contains "Ubuntu")      { return "Ubuntu" }
    return $PadKnownGoodDistro
}

function Get-WslInstallPlan {
    $help = ""
    try {
        # Strip NULs: older wsl.exe ignores WSL_UTF8 and emits UTF-16LE,
        # which a PowerShell 5.1 capture renders with interleaved NULs.
        $help = ((& wsl --help 2>&1 | Out-String) -replace "`0", "")
    } catch {}
    $online = Get-WslOnlineDistros
    $distro = Select-WslInstallDistro $online
    # --no-launch skips the interactive 'create UNIX user' first boot, so
    # this script never waits on a window.  The distro then logs in as root,
    # which the emulator cannot use; Set-WslOrdinaryUser gives it the user
    # that first boot would have made (PAD-661).
    $installArgs  = @("--install", "-d", $distro)
    $fallbackArgs = @("--install", "-d", "Ubuntu")
    if ($help -match '--no-launch') {
        $installArgs  += "--no-launch"
        $fallbackArgs += "--no-launch"
    }
    @{
        InstallArgs  = $installArgs
        # What InstallArgs actually asks for, so no message names a release
        # this run is not installing.
        Distro       = $distro
        # Whatever Ubuntu is current, for when the pinned release cannot be
        # installed on this machine.  Tried only after a NON-ZERO exit, so an
        # install that merely needs its first-run setup finished never turns
        # into a second distro.
        FallbackArgs = $fallbackArgs
        NoLaunch     = [bool]($help -match '--no-launch')
        # --web-download fetches the distro from Microsoft's CDN — the
        # fallback when the Store is broken, blocked, or signed out.
        WebDownload  = [bool]($help -match '--web-download')
        # This machine answered with a catalogue, and the pin is not in it:
        # its wsl.exe is older than the release the app is tested against.
        # `wsl --update` is the one thing that can fix that, and it is worth
        # a try before settling for an older Ubuntu.
        Stale        = [bool](@($online).Count -gt 0 -and
                              @($online) -notcontains $PadKnownGoodDistro)
    }
}

# --- AN UBUNTU THAT LOGS IN AS ROOT --------------------------------------
# What --no-launch leaves behind: Ubuntu's first-boot "create a default Unix
# user" step never ran, so the distro has no user and every `wsl` lands in it
# as root - and as root the emulator's game window stays black (PAD-659,
# PAD-661).  wsl_default_user.sh does that first-boot step without the
# prompt; this makes the user it names the login.
#
# Asked of the default distro on every run, not only right after an install:
# the install that needs a restart is followed by a SECOND run, which is the
# first one that can reach the distro, and every machine an older release set
# up is in the same state.  A distro that already logs in as somebody is left
# alone.  So is the app's own runtime, which carries its own user.
function Set-WslOrdinaryUser {
    if ($script:PadDistro) { return }
    $def = Get-WslDefaultDistro
    if ($null -eq $def) { return }
    $name = $def.Name
    $who = ((& wsl -d $name -- id -un 2>$null | Out-String) -replace "`0", "").Trim()
    if ($LASTEXITCODE -ne 0 -or $who -ne "root") { return }

    Write-Step ("Giving {0} a user account (it logs in as root)..." -f $name)
    $sh = Join-Path $PSScriptRoot "wsl_default_user.sh"
    if (-not (Test-Path -LiteralPath $sh)) {
        Write-FAIL ("{0} user account (wsl_default_user.sh missing beside the installer)" -f $name)
        return
    }
    # -e, never `--`: `--` hands the line to Linux's shell, and wsl.exe quotes
    # only an argument with a space in it, so a Windows path without one
    # (C:\PAD, a source checkout) reached wslpath with its backslashes eaten -
    # "C:PADwsl_default_user.sh".  The GDRE and repair steps below had the
    # same line and the same hole.
    $wslSh = ((& wsl -d $name -u root -e wslpath -a "$sh" | Out-String) -replace "`0", "").Trim()
    $out = @(& wsl -d $name -u root -e bash $wslSh "$env:USERNAME" 2>&1 |
             ForEach-Object { ("$_" -replace "`0", "") })
    $out | Where-Object { $_ -notmatch '^PADUSER=' } |
        ForEach-Object { Write-Host "    $_" }
    $line = $out | Where-Object { $_ -match '^PADUSER=' } | Select-Object -Last 1
    if (-not ($line -match '^PADUSER=(\S+) (\d+)')) {
        Write-FAIL ("{0} user account (could not make one; the emulator's window stays black as root)" -f $name)
        return
    }
    $user = $Matches[1]; $uid = [int]$Matches[2]

    # wsl.conf only counts from the distro's next start; the login WSL reads
    # for a new `wsl` is the distro's DefaultUid.  `wsl --manage
    # --set-default-user` sets it at once where wsl.exe has it; before that,
    # the registry value is the same setting (what `ubuntu.exe config
    # --default-user` always wrote), read when the distro next starts.
    $help = ((& wsl --help 2>&1 | Out-String) -replace "`0", "")
    if ($help -match '--set-default-user') {
        & wsl --manage $name --set-default-user $user *> $null
    }
    $who = ((& wsl -d $name -- id -un 2>$null | Out-String) -replace "`0", "").Trim()
    if ($who -ne $user) {
        $lxss = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss"
        Get-ChildItem $lxss -ErrorAction SilentlyContinue | ForEach-Object {
            $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
            if ($p -and $p.DistributionName -eq $name) {
                Set-ItemProperty $_.PSPath -Name DefaultUid -Value $uid -Type DWord
            }
        }
        # A running distro keeps the login it started with (measured on WSL
        # 2.6: the value was 1000 and `wsl` still said root).  Stopping it
        # makes the next `wsl` start it with the new one, and with wsl.conf's.
        & wsl --terminate $name *> $null
        $who = ((& wsl -d $name -- id -un 2>$null | Out-String) -replace "`0", "").Trim()
    }
    if ($who -eq $user) {
        Write-Installed ("{0} user account '{1}' (it logged in as root)" -f $name, $user)
    } else {
        Write-FAIL ("{0} still logs in as {1}, not '{2}' (the emulator's window stays black as root)" -f $name, $who, $user)
    }
}

# --- No second clock-setter in the distro (PAD-1307) -------------------------
# WSL keeps the guest clock on Windows time; systemd-timesyncd setting it from
# NTP as well fights that (the clock has run up to 2.5% fast), and the
# emulator's sound, paced on that clock, drifts and breaks up.  The clock is
# shared by every distro, so a rig in PAD-Runtime hears Ubuntu's.  Turned off
# here, where Ubuntu is set up; the app also does it at every run start
# (core/timesync.py) for a distro set up some other way.  Same script.
function Disable-WslTimesyncd {
    $def = Get-WslDefaultDistro
    if ($null -eq $def) { return }
    $name = $def.Name
    $script = "[ -d /run/systemd/system ] || exit 0; command -v systemctl >/dev/null || exit 0; " +
              "systemctl is-active --quiet systemd-timesyncd || systemctl is-enabled --quiet systemd-timesyncd 2>/dev/null || exit 0; " +
              "systemctl disable --now systemd-timesyncd >/dev/null 2>&1 && echo PAD_TIMESYNC_OFF"
    $out = ((& wsl -d $name -u root -e sh -c $script 2>$null | Out-String) -replace "`0", "")
    if ($out -match 'PAD_TIMESYNC_OFF') {
        Write-Installed ("{0}: systemd-timesyncd turned off (WSL keeps the clock; the two fought and the sound drifted)" -f $name)
    }
}

# --- Firmware virtualization probe ---------------------------------------
# WSL2 boots a real utility VM, so with virtualization switched off in the
# BIOS/UEFI every install/first-launch dies with 0x80370102 ("virtualization
# is not enabled").  wsl.exe does print that, but in plain console color —
# it scrolled past a user unnoticed through three support round-trips while
# the colored text around it drew the eye (PAD-21).  HypervisorPresent=True
# means a hypervisor is already running, which is fine regardless of what
# the firmware flag reads (Windows reports it False once a hypervisor owns
# the CPU).  Only trust "disabled" when no hypervisor is running AND the
# firmware flag explicitly reads False; a query error means "don't know",
# never "disabled".
function Test-VirtualizationDisabled {
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction Stop
        if ($cs.HypervisorPresent) { return $false }
        $cpu = @(Get-CimInstance Win32_Processor -ErrorAction Stop)[0]
        if ($null -eq $cpu.VirtualizationFirmwareEnabled) { return $false }
        return (-not $cpu.VirtualizationFirmwareEnabled)
    } catch { return $false }
}

function Write-VirtualizationBanner {
    Write-Host ""
    Write-Host "  ============================================================" -ForegroundColor Red
    Write-Host "  HARDWARE VIRTUALIZATION IS DISABLED ON THIS MACHINE"          -ForegroundColor Red
    Write-Host "  ============================================================" -ForegroundColor Red
    Write-Host "  WSL2 runs Linux in a virtual machine, and this computer's"    -ForegroundColor Red
    Write-Host "  BIOS/UEFI firmware has virtualization switched off, so the"   -ForegroundColor Red
    Write-Host "  WSL2/Ubuntu install cannot succeed no matter how many times"  -ForegroundColor Red
    Write-Host "  it is re-run.  To fix it:"                                    -ForegroundColor Red
    Write-Host "    1. Reboot into the BIOS/UEFI setup screen (usually Del,"    -ForegroundColor Yellow
    Write-Host "       F2 or F10 during power-on)."                             -ForegroundColor Yellow
    Write-Host "    2. Enable the option named Intel VT-x, AMD-V, SVM Mode,"    -ForegroundColor Yellow
    Write-Host "       or Virtualization Technology (often under Advanced or"   -ForegroundColor Yellow
    Write-Host "       CPU settings)."                                          -ForegroundColor Yellow
    Write-Host "    3. Save, boot back into Windows, re-run this installer."    -ForegroundColor Yellow
    Write-Host "  If the firmware has no such option, this machine cannot run"  -ForegroundColor Yellow
    Write-Host "  WSL2 - the WSL-side features need a different PC."            -ForegroundColor Yellow
    Write-Host ""
}

# --- WSL2 restart-pending marker -----------------------------------------
# `wsl --install` on a machine without WSL2 enables Windows features that
# only take effect after a RESTART.  Users who skip it (or use Shut down,
# which with Fast Startup is NOT a restart) re-run the installer and used
# to get the identical "reboot required" banner with no hint that the
# restart never happened (PAD-16: a user looped on this).  We record which
# boot session ran `wsl --install`; a re-run in the SAME session can then
# say "you haven't restarted yet" instead of reinstalling into the void.
$script:RestartMarker = Join-Path $env:ProgramData `
    "Pinball Asset Decryptor\wsl_restart_pending.txt"

# --- Did an install ever actually enable anything? -----------------------
# The marker above is a CLAIM, and releases before PAD-164 wrote it whether
# `wsl --install` had worked or not - so a machine that installed nothing was
# told, run after run, that a Windows restart was the only step left.  Those
# lying markers are on users' disks now, and the fix must not trust them.
#
# Windows knows the answer: `wsl --install` turns Windows features ON, and a
# feature reads Disabled only if nothing ever enabled it (Enabled once it is
# on, EnablePending between the enable and the restart).  Either feature being
# on is enough to believe the marker - VirtualMachinePlatform in particular
# can have been switched on by something else entirely, and a wrong "your
# marker is a lie" would re-run an install that really was only waiting.
# A missing or erroring cmdlet means "don't know", never "disabled".
function Test-WslFeatureEnabled {
    try {
        foreach ($name in @("Microsoft-Windows-Subsystem-Linux",
                            "VirtualMachinePlatform")) {
            $f = Get-WindowsOptionalFeature -Online -FeatureName $name `
                -ErrorAction Stop
            if ($f -and $f.State -ne "Disabled") { return $true }
        }
        return $false
    } catch { return $true }
}

function Get-BootSessionId {
    # LastBootUpTime only changes on a real restart (a Fast Startup
    # "Shut down" resumes the same kernel session) — which is exactly
    # the event WSL2 setup is waiting for.
    try {
        (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToFileTime().ToString()
    } catch { "" }
}

function Write-Step($msg)  { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }
function Write-OK($n)        { Write-Host "  [OK] $n"        -ForegroundColor Green;  $script:results += [PSCustomObject]@{Name=$n;Status="OK"} }
function Write-Installed($n) { Write-Host "  [INSTALLED] $n" -ForegroundColor Green;  $script:results += [PSCustomObject]@{Name=$n;Status="Installed"} }
function Write-FAIL($n)      { Write-Host "  [MISSING] $n"   -ForegroundColor Red;    $script:results += [PSCustomObject]@{Name=$n;Status="Missing"} }
function Write-SKIP($n)      { Write-Host "  [SKIP] $n"      -ForegroundColor Yellow; $script:results += [PSCustomObject]@{Name=$n;Status="Skipped"} }

# =========================================================================
# Per-manufacturer prerequisite manifest
# =========================================================================
# Each entry maps a manufacturer to the WSL-side and host-side packages it
# needs.  WSL packages are installed via apt inside Ubuntu.  Host packages
# are installed via winget.
#
# Tool labels include the *reason* so the user understands what they get.

$ManufacturerPrereqs = [ordered]@{
    "Pinball Brothers" = @{
        Description  = "ABBA, Alien, Queen, Predator (.upd files + Clonezilla ISOs)"
        WslPackages  = @(
            @{ probe="debugfs"; pkg="e2fsprogs"; label="e2fsprogs/debugfs"; reason="Clonezilla .iso extraction (Alien / Queen)" }
        )
        HostPackages = @()
    }

    "Spooky Pinball" = @{
        Description  = "Beetlejuice, Evil Dead, R&M, Halloween, Looney Tunes + many more"
        WslPackages  = @(
            @{ probe="partclone.ext4";   pkg="partclone";              label="partclone";          reason="Clonezilla restore image extraction" }
            @{ probe="debugfs";          pkg="e2fsprogs";              label="e2fsprogs/debugfs";  reason="ext4 filesystem extraction" }
            @{ probe="zstd";             pkg="zstd python3-zstandard"; label="zstd + python3-zstandard"; reason="zstd-compressed Clonezilla images (Beetlejuice, Looney Tunes)" }
        )
        HostPackages = @(
            @{ command="gpg";    winget="GnuPG.GnuPG";   label="GnuPG (gpg)"; manualUrl="https://gnupg.org/download/"; reason="UM/H78 .pkg decryption + Beetlejuice signing" }
            @{ command="ffmpeg"; winget="Gyan.FFmpeg";   label="ffmpeg";  manualUrl="https://www.gyan.dev/ffmpeg/builds/";    reason="Audio resampling on Write + P3 VID-to-MP4 conversion" }
        )
    }

    "Barrels of Fun" = @{
        Description  = "Labyrinth, Dune, Winchester (.fun files)"
        WslPackages  = @(
            @{ probe="gpg";      pkg="gnupg"; label="gnupg (in WSL)";    reason=".fun GPG decryption / re-encryption" }
            @{ probe="tar";      pkg="tar";   label="tar (in WSL)";      reason="Archive packing/unpacking" }
            @{ probe="pigz";     pkg="pigz";  label="pigz (in WSL)";     reason="Packs the update on every processor core - a much faster Write" }
            @{ probe="curl";     pkg="curl";  label="curl (in WSL)";     reason="Downloads GDRE Tools release zip" }
            @{ probe="unzip";    pkg="unzip"; label="unzip (in WSL)";    reason="Unpacks GDRE Tools release zip" }
            @{ probe="xvfb-run"; pkg="xvfb";  label="xvfb (in WSL)";     reason="Headless X server for GDRE Tools on WSL/Linux" }
            @{ probe="cwebp";    pkg="webp";  label="webp / cwebp (in WSL)"; reason="Texture re-import during Write pipeline" }
        )
        HostPackages = @()
        # Custom post-install: GDRE Tools doesn't live in apt; we
        # fetch the latest GitHub release and install it to
        # /opt/gdre_tools/ with a /usr/local/bin/gdre_tools wrapper.
        # See InstallGdreTools below.
        Custom       = @("InstallGdreTools")
    }

    "Chicago Gaming Company" = @{
        Description  = "Medieval Madness Remake, AFM Remake, MB Remake, Pulp Fiction (.img installer images)"
        WslPackages  = @(
            @{ probe="debugfs"; pkg="e2fsprogs"; label="e2fsprogs/debugfs"; reason="ext4 read/write on installer P3 + emmc.img P2" }
            @{ probe="xxd";     pkg="xxd";       label="xxd";              reason="Reading the inner emmc.img MBR partition table" }
        )
        HostPackages = @(
            # Gyan.FFmpeg is the FULL build (bundles ffplay.exe) -- the
            # "essentials" build omits ffplay, which breaks Replace-Audio
            # preview.  ffmpeg also does the Replace-Audio format-match
            # (resample / channel / bit-depth) at Write time and the
            # optional DMD-scene MP4 assembly.
            # Probed by ffplay, not ffmpeg: an "essentials" build (or the
            # copy bundled with the app) satisfies `ffmpeg -version` while
            # leaving Replace-Audio preview with no player at all (PAD-92).
            @{ command="ffmpeg"; probe="ffplay"; winget="Gyan.FFmpeg"; label="ffmpeg + ffplay"; manualUrl="https://www.gyan.dev/ffmpeg/builds/ (pick the *full* build, not essentials)"; reason="Replace Audio: format-match replacements on Write + ffplay preview" }
        )
        PipPackages  = @(
            @{ probe="faster_whisper"; pkg="faster-whisper"; label="faster-whisper"; reason="Auto-transcribe samples to callouts.csv (uses NVIDIA CUDA when available)" }
        )
    }

    "Jersey Jack Pinball" = @{
        Description  = "Wonka, GnR, Hobbit, Wizard of Oz, Avatar, etc. (.iso disk images)"
        WslPackages  = @(
            # Every JJP flow loop-mounts the ext4 image it pulls out of the
            # .iso, which is why the plugin declares the same loop-device
            # prerequisite Stern does.  Listed here so the WSL-version check
            # below (a WSL 1 distro has no loop devices at all) covers a JJP
            # user too, not only a Stern one.
            @{ probe="losetup";        pkg="util-linux mount";   label="util-linux (losetup/mount, in WSL)"; reason="Loop-mounts the game image extracted from the .iso" }
            @{ probe="partclone.ext4"; pkg="partclone";          label="partclone";              reason="ISO partition extraction" }
            @{ probe="debugfs";        pkg="e2fsprogs";          label="e2fsprogs/debugfs";      reason="ext4 filesystem extraction" }
            @{ probe="xorriso";        pkg="xorriso";            label="xorriso";                reason="ISO rebuild for Write pipeline" }
            @{ probe="pigz";           pkg="pigz";               label="pigz";                   reason="Parallel gzip - speeds up large image work" }
            @{ probe="ffmpeg";         pkg="ffmpeg";             label="ffmpeg (in WSL)";        reason="Audio processing for Write pipeline" }
            @{ probe="python3";        pkg="python3-zstandard";  label="python3-zstandard";      reason="zstd-compressed images" }
            # Probed by compiling, not by 'which gcc': the gcc package only
            # *recommends* libc6-dev, so a WSL without recommended packages
            # has the compiler but none of its headers.
            @{ probe="gcc";            pkg="gcc libc6-dev";      label="gcc + libc6-dev";        reason="Builds the decrypt/encrypt hooks for dongle extraction";
               probeCmd="gcc -include stdio.h -x c /dev/null -c -o /var/tmp/ccprobe.o" }
        )
        HostPackages = @()
    }

    "Stern Pinball" = @{
        Description  = "Spike 2: Godzilla, Jurassic Park, Deadpool, Star Wars, Iron Maiden + more (SD-card images)"
        # Blip-free callouts (v0.94.0+) and full-size video replacement grow
        # files inside the card's ext4 partition through WSL2 — without it
        # every Stern build silently falls back to the standard build with the
        # brief original-sound scrap (a tester's two-stage spinner click).
        # losetup/mount ship in Ubuntu's stock util-linux/mount packages, so
        # this entry is normally a no-op install; its real job is pulling in
        # the WSL2 + Ubuntu framework step for Stern users.
        WslPackages  = @(
            @{ probe="losetup"; pkg="util-linux mount"; label="util-linux (losetup/mount, in WSL)"; reason="Blip-free callouts + full-size video replacement: loop-mounts the card image to grow files in its ext4 partition" }
            # Simon (2026-12-03): the Multi-boot tab's card of editions reads every image's settings table INSIDE WSL
            # (mkmulticard.edition_for_plan -> AdjustmentTable, whose name scan is numpy since PAD-626); a WSL Python
            # without numpy refused every editions card ("settings could not be read (No module named 'numpy')")
            @{ probe="python3-numpy"; pkg="python3-numpy"; label="numpy (in WSL)"; reason="Multi-boot tab: reads each image's settings when building a card of editions";
               probeCmd="python3 -c 'import numpy'" }
            # The Emulate tab.  These are what let the rig in tools\spike2_emu
            # build the guest and run the machine's own armhf binary; without
            # them the tab starts and the run dies at the first missing tool.
            # fuse2fs itself is NOT listed: cardmount.sh fetches it into a
            # private prefix with `apt-get download`, deliberately, because that
            # needs no root - but it does need fusermount3 to be present and
            # setuid, which is what the fuse3 package provides.
            # A STATIC qemu-arm counts too (PAD-139): Ubuntu 26.04 ships the
            # interpreter as plain /usr/bin/qemu-arm in qemu-user and has no
            # qemu-arm-static at all, so probing the name reported a working
            # install as missing.  Static, because 24.04's qemu-user ships a
            # DYNAMIC qemu-arm the rig cannot use - the rig's own pad_qemu_arm
            # asks the same two questions.  setupfix.sh (the repair below)
            # knows the package is qemu-user-binfmt there.
            @{ probe="qemu-arm-static";        pkg="qemu-user-static";         label="qemu-user-static";        reason="Emulate tab: runs the machine's own 32-bit ARM game binary on this PC";
               probeCmd="command -v qemu-arm-static || (test -x /usr/bin/qemu-arm && ! ldd /usr/bin/qemu-arm 2>&1 | grep -q '=>')" }
            @{ probe="arm-linux-gnueabihf-gcc"; pkg="gcc-arm-linux-gnueabihf"; label="ARM cross-compiler";      reason="Emulate tab: builds the LD_PRELOAD hardware shim the game runs against" }
            # The NATIVE compiler, which is a different one from the line
            # above and was left off this list until a user turned up with the
            # cross compiler, a shim that built fine, and no gcc — so the run
            # died half a minute in on the renderer.  Probed by compiling for
            # the same reason the JJP entry is: gcc only *recommends*
            # libc6-dev, so the compiler can be on PATH with no headers.
            @{ probe="gcc";                    pkg="gcc libc6-dev";            label="gcc + libc6-dev";         reason="Emulate tab: builds padglhost, the native renderer that draws the game's picture";
               probeCmd="gcc -include stdio.h -x c /dev/null -c -o /var/tmp/ccprobe.o" }
            @{ probe="debugfs";                pkg="e2fsprogs";                label="e2fsprogs/debugfs";       reason="Emulate tab: builds the guest filesystem out of a card image, without root" }
            @{ probe="fusermount3";            pkg="fuse3";                    label="fuse3 (fusermount3)";     reason="Emulate tab: mounts a card read-only so a title runs without extracting 6 GB" }
            # IN WSL, and that is the whole point of the line: there is an
            # ffmpeg in HostPackages below and the app bundles a third one on
            # PATH, so this machine can have two of them and still be the
            # machine that fails.  The game decodes neither its video nor its
            # audio itself; both are done Linux-side, so without this the
            # emulator starts perfectly and plays a black, silent window.
            @{ probe="ffmpeg";                 pkg="ffmpeg";                   label="ffmpeg (in WSL)";         reason="Emulate tab: decodes the game's video and sound, which the game cannot decode itself" }
            # SAVE STATES, and it is the one line here whose absence used to
            # stop the emulator dead.  Every Start since v0.126.0 boots the
            # checkpointable shape, that shape umounts the old root with a
            # NATIVE STATIC busybox after pivoting away from the host tree,
            # and no machine has one by default.  The rig now falls back to
            # the ordinary boot instead of refusing to start, so what this
            # supplies is the feature; probed by name because that is the
            # file the pivot copies (Ubuntu's busybox-initramfs is dynamic
            # and would not do).
            @{ probe="/bin/busybox";           pkg="busybox-static";           label="busybox-static";          reason="Emulate tab: save states - the guest boots in the one shape that can be frozen and reloaded";
               probeCmd="test -f /bin/busybox && ! ldd /bin/busybox 2>&1 | grep -q '=>'" }
            # MULTI-BOOT CARDS, and the one line here that is not about
            # running a game at all.  The boot menu a card with several games
            # starts up into is an ARM program built by codeselect/Makefile,
            # so the build needs `make` as much as it needs the compiler two
            # lines up - but make is not a compiler, so nobody put it on a
            # list, and a WSL that has never built anything has not got one.
            # A user's Build came back with the shell's own words from inside
            # one of our scripts, `make: command not found`, on a machine
            # whose emulator was perfect (PAD-126).
            @{ probe="make";                   pkg="make";                     label="make";                    reason="Multi-boot tab: builds the boot menu program a multi-game card starts up into" }
        )
        HostPackages = @(
            # Probed by ffplay (see the CGC entry): ffmpeg alone is not
            # enough for the preview, and ffmpeg alone is what the app bundles.
            @{ command="ffmpeg"; probe="ffplay"; winget="Gyan.FFmpeg"; label="ffmpeg + ffplay"; manualUrl="https://www.gyan.dev/ffmpeg/builds/ (pick the *full* build, not essentials)"; reason="Replace Audio/Video preview (ffplay), spectrogram + format conversion (ffmpeg)" }
        )
        # The Spike 2 audio ENGINE is pure-Python and needs these pip
        # packages (WSL above is only the ext4 file-growth path, not the
        # codec).  As of v0.15.x the installer bundles them into the app's
        # Python already, so on a fresh install these usually report [OK]; this
        # entry is what lets an EXISTING install pick them up via Install
        # Missing (previously there was no Spike 2 option at all).
        PipPackages  = @(
            @{ probe="unicorn";        pkg="unicorn";        label="unicorn";        reason="ARM emulator that drives the card's firmware to recover the audio codec keystream" }
            @{ probe="capstone";       pkg="capstone";       label="capstone";       reason="Locates the codec's companding point when re-encoding replaced audio" }
            @{ probe="numpy";          pkg="numpy";          label="numpy";          reason="Audio sample array math in the decode / re-encode pipeline" }
            @{ probe="faster_whisper"; pkg="faster-whisper"; label="faster-whisper"; reason="Auto-name call-outs: transcribe spoken voice clips to name the WAVs" }
            # THE EMULATOR'S SPEAKER, and it goes into THIS Python on purpose.
            # WSLg's audio hop is measurably damaged (+16 dB of error against
            # -14.8 dB for the direct path), so a WSL run serves the guest's
            # PCM to a WINDOWS Python that opens the sound device itself.  The
            # rig used to hunt for one the user had installed and tell him to
            # run `py -m pip install sounddevice` when it found none - which
            # on the PC that reported PAD-95 answered that `py` is not a
            # program on it.  The app already ships an interpreter; this is
            # what gives that interpreter the one package it lacks, and the
            # Emulate tab now points here rather than at a terminal.
            @{ probe="sounddevice";    pkg="sounddevice";    label="sounddevice";    reason="Emulate tab: plays the emulated game's sound out of Windows directly, instead of through WSLg's damaged audio hop" }
        )
    }
}

# =========================================================================
# -WslOnly: switch WSL2 on, and stop there (PAD-1103)
# =========================================================================
# THE STEP A NEWCOMER CANNOT DO, AND THE ONLY ONE.  A Pinside helper set PAD
# up on several PCs and every one needed WSL2 and then Ubuntu-24.04 installed
# by hand from a command line, because the Windows installer left its
# prerequisites box unticked and the full installer below insists on an
# Ubuntu of the right release before anything works.  Neither is needed any
# more: the app imports its own Linux (core/runtime.py), and the import only
# asks that WSL itself be on.  So this does exactly that - `wsl --install
# --no-distribution` - and says what comes next.  After it, Install Missing in
# the app installs that Linux with every tool already in it.
#
# Same restart marker as the full install (the app's prerequisite strip reads
# it to say "restart Windows" rather than "install WSL"), and the same rule
# about it: written only when something was installed that waits on a
# restart, and removed otherwise, because a marker from an install that did
# not happen is a lie the next run would repeat (PAD-164).
# `wsl --status` exits 0 with Windows' Virtual Machine Platform switched off
# - the Store's WSL installs either way - so on its own it called PAD-1564's
# PC "already set up" while nothing could start there.  WSL 2 starts every
# Linux through the vmcompute service, which only that feature (or Hyper-V)
# brings, and it is there the moment the feature is on and Windows restarted.
# With Hyper-V on, the service is there while the feature WSL 2 asks for is
# off, so the feature is read too ("" = Windows would not say: believed on).
function Test-VmPlatformOn {
    if (-not (Get-Service -Name vmcompute -ErrorAction SilentlyContinue)) { return $false }
    return (@("", "Enabled") -contains (Get-WslFeatureState "VirtualMachinePlatform"))
}

# Enabled, EnablePending (on after the restart), Disabled, DisablePending,
# DisabledWithPayloadRemoved, or "" when Windows would not say.
function Get-WslFeatureState($name) {
    try {
        $f = Get-WindowsOptionalFeature -Online -FeatureName $name -ErrorAction Stop
        if ($f) { return [string]$f.State }
    } catch {}
    return ""
}

# The features this Windows needs for WSL 2 that are off.  Windows 11 needs
# only the Virtual Machine Platform; Windows 10 the WSL feature as well.
function Get-WslFeaturesOff {
    $need = @("VirtualMachinePlatform")
    if ([Environment]::OSVersion.Version.Build -lt 22000) {
        $need += "Microsoft-Windows-Subsystem-Linux"
    }
    return @($need | Where-Object { (Get-WslFeatureState $_) -like "Disable*" })
}

# PAD-2316: virtualization on in the BIOS, the features on, and Windows still
# started without its hypervisor.  That is a Windows start-up setting
# (hypervisorlaunchtype Off), which guides for other virtual machine apps,
# Android emulators and games have people change.  Only asked once the
# features are on; anything Windows will not say reads as "not that".
function Test-HypervisorOff {
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction Stop
        if ($null -eq $cs.HypervisorPresent -or $cs.HypervisorPresent) { return $false }
        $cpu = @(Get-CimInstance Win32_Processor -ErrorAction Stop)[0]
        return ($cpu.VirtualizationFirmwareEnabled -eq $true)
    } catch { return $false }
}

# Line 1 is the boot session (all that older releases of the app read); line 2
# is what waits on the restart: features, features-direct or hypervisor.
function Set-RestartMarker($bootId, $what) {
    try {
        New-Item -ItemType Directory -Force (Split-Path -Parent $script:RestartMarker) | Out-Null
        Set-Content -LiteralPath $script:RestartMarker -Value @($bootId, $what)
    } catch {}
}

function Enable-WslFeaturesDirect {
    # What `wsl --install` itself does underneath.  3010 = done, restart due.
    Write-Host "  Switching on the Windows features WSL2 runs on..." -ForegroundColor Cyan
    $codes = @()
    foreach ($f in @("Microsoft-Windows-Subsystem-Linux", "VirtualMachinePlatform")) {
        & dism.exe /online /enable-feature /featurename:$f /all /norestart
        $codes += $LASTEXITCODE
    }
    if (@($codes | Where-Object { $_ -ne 0 -and $_ -ne 3010 }).Count -eq 0) {
        # The WSL 2 kernel comes with WSL's own update, not the feature.
        & wsl --update *> $null
        $script:FeaturesExit = 0
    } else {
        $script:FeaturesExit = 1
    }
}

function Write-WindowsRepairSteps {
    Write-Host "  What to do:" -ForegroundColor Yellow
    Write-Host "    1. Finish every update in Settings > Windows Update, then use Restart." -ForegroundColor Yellow
    Write-Host "    2. Run this again (Install Missing in the app)." -ForegroundColor Yellow
    Write-Host "    3. Still the same? Windows can repair itself. In an administrator" -ForegroundColor Yellow
    Write-Host "       PowerShell window run:   dism.exe /online /cleanup-image /restorehealth" -ForegroundColor Yellow
    Write-Host "       Then restart and run this once more." -ForegroundColor Yellow
}

# The error Windows logged when its hypervisor did not start, one line, or "".
function Get-HypervisorFailure {
    try {
        $boot = (Get-CimInstance Win32_OperatingSystem -ErrorAction Stop).LastBootUpTime
        $e = Get-WinEvent -MaxEvents 1 -ErrorAction Stop -FilterHashtable @{
            LogName = "System"; Level = 1, 2
            ProviderName = "Microsoft-Windows-Hyper-V-Hypervisor"
            StartTime = $boot.AddMinutes(-2) }
        return (($e.Message -replace "\s+", " ").Trim())
    } catch { return "" }
}

# *$triedBefore*: this setup already switched it on and Windows has restarted.
function Enable-Hypervisor($bootId, $triedBefore) {
    Write-Host ""
    Write-Host "  WSL2 is installed, but Windows started without its hypervisor, the part" -ForegroundColor Yellow
    Write-Host "  that runs WSL2's Linux.  Virtualization is on in the BIOS." -ForegroundColor Yellow
    Write-Host "  Setting Windows to start its hypervisor..." -ForegroundColor Cyan
    & bcdedit.exe /set hypervisorlaunchtype auto
    $set = $LASTEXITCODE
    if ($set -ne 0) {
        Write-Host "  Windows refused the change.  Its own words are above." -ForegroundColor Red
        Write-Host "  By hand, in an administrator Command Prompt:" -ForegroundColor Yellow
        Write-Host "    bcdedit /set hypervisorlaunchtype auto" -ForegroundColor Yellow
        Write-Host "  Then restart Windows." -ForegroundColor Yellow
        Write-FAIL ("WSL2 (Windows' hypervisor is off and could not be switched on, exit {0})" -f $set)
        $script:WslSetupCode = 1; return
    }
    if ($triedBefore) {
        # Asking for the same restart again would be the loop this ends.  The
        # marker stays, so the app goes on saying what is really wrong.
        Write-Host ""
        Write-Host "  This was already set before the last restart, and the hypervisor still" -ForegroundColor Red
        Write-Host "  did not start.  Something else on this PC is stopping it." -ForegroundColor Red
        $why = Get-HypervisorFailure
        if ($why) { Write-Host ("  Windows recorded: {0}" -f $why) -ForegroundColor Yellow }
        Write-Host "  What to check:" -ForegroundColor Yellow
        Write-Host "    1. Update the BIOS from the PC or motherboard maker, then check that" -ForegroundColor Yellow
        Write-Host "       virtualization is still on there." -ForegroundColor Yellow
        Write-Host "    2. Update or remove other virtual machine apps and Android emulators." -ForegroundColor Yellow
        Write-Host "    3. Restart Windows and run this again (Install Missing in the app)." -ForegroundColor Yellow
        Write-FAIL "WSL2 (Windows' hypervisor did not start)"
        $script:WslSetupCode = 1; return
    }
    Set-RestartMarker $bootId "hypervisor"
    Write-Installed "Windows' hypervisor (restart required)"
    $script:WslSetupCode = 3010; return
}

function Install-WslPlatform {
    Write-Step "Checking WSL2..."
    $bootId = Get-BootSessionId
    $pendingSince = $null
    $pendingWhat = ""
    if (Test-Path -LiteralPath $script:RestartMarker) {
        $mark = @(Get-Content -LiteralPath $script:RestartMarker -ErrorAction SilentlyContinue)
        if ($mark.Count -gt 0) { $pendingSince = $mark[0] }
        if ($mark.Count -gt 1) { $pendingWhat = $mark[1] }
    }
    $sameBoot = [bool]($bootId -and $pendingSince -eq $bootId)
    # Set up before, and Windows has restarted since.
    $restarted = [bool]($bootId -and $pendingSince -and $pendingSince -ne $bootId)

    $ok = $false
    try {
        & wsl --status *> $null
        $ok = (($LASTEXITCODE -eq 0) -and (Test-VmPlatformOn))
    } catch {}
    if ($ok -and -not (Test-HypervisorOff)) {
        Remove-Item -LiteralPath $script:RestartMarker -Force -ErrorAction SilentlyContinue
        Write-OK "WSL2 (already set up)"
        $script:WslSetupCode = 0; return
    }
    if (Test-VirtualizationDisabled) {
        Write-VirtualizationBanner
        Write-FAIL "WSL2 (virtualization disabled in BIOS/UEFI)"
        $script:WslSetupCode = 2; return
    }
    # A feature that reads off is not waiting on any restart.
    if ($sameBoot -and (Test-WslFeatureEnabled) -and @(Get-WslFeaturesOff).Count -eq 0) {
        Write-Host "  WSL2 is installed and waiting on a Windows restart (use Restart, not Shut down)." -ForegroundColor Yellow
        Write-SKIP "WSL2 (waiting on a Windows restart)"
        $script:WslSetupCode = 3010; return
    }
    if ($ok) {
        Enable-Hypervisor $bootId ($restarted -and $pendingWhat -eq "hypervisor")
        return
    }

    # PAD-2316: "successful, restart" was said again after every restart,
    # because nothing looked at what the restart had done.
    $what = "features"
    $exit = 1
    if ($restarted -and (Get-WslFeatureState "VirtualMachinePlatform") -eq "EnablePending") {
        Write-Host "  Windows restarted, but it has not finished switching WSL2's feature on." -ForegroundColor Yellow
        Write-Host "  An unfinished Windows update usually holds it up.  Finish every update in" -ForegroundColor Yellow
        Write-Host "  Settings > Windows Update, then use Restart (not Shut down)." -ForegroundColor Yellow
        Set-RestartMarker $bootId $what
        Write-SKIP "WSL2 (waiting on Windows Update and a restart)"
        $script:WslSetupCode = 3010; return
    }
    if ($restarted -and @(Get-WslFeaturesOff).Count -gt 0) {
        Write-Host "  WSL2 was set up before and Windows has restarted, but the Windows feature" -ForegroundColor Yellow
        Write-Host "  it runs on is off: the change did not stay." -ForegroundColor Yellow
        if ($pendingWhat -eq "features-direct") {
            # Twice now.  The marker goes, so a run after the repair starts over.
            Remove-Item -LiteralPath $script:RestartMarker -Force -ErrorAction SilentlyContinue
            Write-Host "  That has now happened twice, so Windows itself is undoing it." -ForegroundColor Red
            Write-WindowsRepairSteps
            Write-FAIL "WSL2 (Windows switched its feature off again during the restart)"
            $script:WslSetupCode = 1; return
        }
        $what = "features-direct"
        Enable-WslFeaturesDirect
        $exit = $script:FeaturesExit
    } else {
        Write-Host "  Installing WSL2 (no Linux distro: the app brings its own). This can take a few minutes..." -ForegroundColor Cyan
        $help = ""
        try { $help = ((& wsl --help 2>&1 | Out-String) -replace "`0", "") } catch {}
        if ($help -match '--no-distribution') {
            & wsl --install --no-distribution
            $exit = $LASTEXITCODE
            if ($exit -ne 0 -and $help -match '--web-download') {
                Write-Host ("  wsl --install exited with code {0} - retrying with --web-download (skips the Microsoft Store)..." -f $exit) -ForegroundColor Cyan
                & wsl --install --no-distribution --web-download
                $exit = $LASTEXITCODE
            }
        }
        # An older wsl.exe with no --no-distribution (it would install Ubuntu
        # with no way to say otherwise), an install it refused, or one that
        # said "successful" and left the feature off: switch the features on
        # directly.
        if ($exit -ne 0 -or @(Get-WslFeaturesOff).Count -gt 0) {
            Enable-WslFeaturesDirect
            $exit = $script:FeaturesExit
        }
    }
    $off = @(Get-WslFeaturesOff)
    if ($exit -ne 0 -or $off.Count -gt 0) {
        Remove-Item -LiteralPath $script:RestartMarker -Force -ErrorAction SilentlyContinue
        Write-Host ""
        if ($exit -ne 0) {
            Write-Host "  WSL2 was NOT installed.  The error text above, from Windows itself, says why." -ForegroundColor Red
            Write-Host "  Restarting will not change this - nothing is waiting on a restart." -ForegroundColor Yellow
            Write-Host "  By hand, in an administrator PowerShell window:   wsl --install --no-distribution" -ForegroundColor Yellow
        } else {
            Write-Host "  WSL2 was NOT installed.  Windows reported success, but this is still off:" -ForegroundColor Red
            Write-Host ("    {0}" -f ($off -join ", ")) -ForegroundColor Red
            Write-WindowsRepairSteps
        }
        Write-FAIL "WSL2 (not installed)"
        $script:WslSetupCode = 1; return
    }

    $ok = $false
    try {
        & wsl --status *> $null
        $ok = (($LASTEXITCODE -eq 0) -and (Test-VmPlatformOn))
    } catch {}
    if ($ok -and (Test-HypervisorOff)) {
        Enable-Hypervisor $bootId $false
        return
    }
    if ($ok) {
        Remove-Item -LiteralPath $script:RestartMarker -Force -ErrorAction SilentlyContinue
        Write-Installed "WSL2 (ready, no restart needed)"
        $script:WslSetupCode = 0; return
    }
    if ($restarted) {
        # A restart is only worth asking for again when Windows has a change
        # waiting on one.  The feature plainly on and WSL2 still not answering
        # is something a restart has already failed to fix.
        $vmp = Get-WslFeatureState "VirtualMachinePlatform"
        $sub = Get-WslFeatureState "Microsoft-Windows-Subsystem-Linux"
        if ($vmp -eq "Enabled" -and $sub -ne "EnablePending") {
            Remove-Item -LiteralPath $script:RestartMarker -Force -ErrorAction SilentlyContinue
            Write-Host ""
            Write-Host "  Windows has restarted and WSL2's feature is on, but WSL2 still cannot" -ForegroundColor Red
            Write-Host "  start.  This is what WSL2 itself says:" -ForegroundColor Red
            & wsl --status
            Write-WindowsRepairSteps
            Write-FAIL "WSL2 (installed, but it cannot start after a restart)"
            $script:WslSetupCode = 1; return
        }
    }
    Set-RestartMarker $bootId $what
    Write-Installed "WSL2 (restart required)"
    $script:WslSetupCode = 3010; return
}

if ($WslOnly) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Pinball Asset Decryptor - Setting up WSL2"                  -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    # Called bare, never assigned: wsl.exe and dism print straight to this
    # window (captured, PowerShell 5.1 mangles them), and anything a
    # function prints would land in its return value.  Hence the variable.
    $script:WslSetupCode = 1
    Install-WslPlatform
    $code = $script:WslSetupCode
    Write-Host ""
    switch ($code) {
        0 {
            Write-Host "  WSL2 is ready.  Open Pinball Asset Decryptor and click 'Install Missing'" -ForegroundColor Green
            Write-Host "  above the tabs: it installs the app's own Linux, with every tool in it." -ForegroundColor Green
        }
        3010 {
            Write-Host "  RESTART WINDOWS to finish (use Restart, not Shut down)." -ForegroundColor Yellow
            Write-Host "  Then open Pinball Asset Decryptor and click 'Install Missing' above the" -ForegroundColor Yellow
            Write-Host "  tabs: it installs the app's own Linux, with every tool in it."         -ForegroundColor Yellow
        }
    }
    if (-not $Unattended -or ($code -ne 0 -and $code -ne 3010)) {
        Read-Host "Press Enter to close this window"
    }
    exit $code
}

# =========================================================================
# Manufacturer picker
# =========================================================================
Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Pinball Asset Decryptor - Prerequisite Installer"          -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Pick the manufacturers you plan to use.  We'll install only"
Write-Host "the tools those plugins actually need."
Write-Host ""

$mfrList = @($ManufacturerPrereqs.Keys)
for ($i = 0; $i -lt $mfrList.Count; $i++) {
    $name = $mfrList[$i]
    $desc = $ManufacturerPrereqs[$name].Description
    Write-Host ("  [{0}] {1}" -f ($i + 1), $name) -ForegroundColor White
    Write-Host ("       {0}" -f $desc)            -ForegroundColor Gray
}
Write-Host ("  [a] All of the above")             -ForegroundColor White
Write-Host ""
$pick = Read-Host "Enter numbers separated by commas (e.g. '2,4'), or 'a' for all"

$selected = @()
if ($pick.Trim().ToLower() -eq "a") {
    $selected = $mfrList
} else {
    foreach ($tok in ($pick -split "[,\s]+")) {
        $tok = $tok.Trim()
        if ($tok -match '^\d+$') {
            $idx = [int]$tok - 1
            if ($idx -ge 0 -and $idx -lt $mfrList.Count) {
                $selected += $mfrList[$idx]
            }
        }
    }
}

if ($selected.Count -eq 0) {
    Write-Host "`nNo manufacturers selected - nothing to install." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
    exit 0
}

Write-Host ""
Write-Host "Selected: $($selected -join ', ')" -ForegroundColor Green

# =========================================================================
# Build the deduplicated install set
# =========================================================================
# WSL probes deduped by .probe, host commands deduped by .command.  Each
# tool tracks WHICH manufacturers asked for it so we can show that to
# the user.

$wslByProbe  = @{}
$hostByCmd   = @{}
$pipByProbe  = @{}

foreach ($mfr in $selected) {
    foreach ($pkg in $ManufacturerPrereqs[$mfr].WslPackages) {
        $key = $pkg.probe
        if ($wslByProbe.ContainsKey($key)) {
            $wslByProbe[$key].for += $mfr
        } else {
            $copy = $pkg.Clone()
            $copy["for"] = @($mfr)
            $wslByProbe[$key] = $copy
        }
    }
    foreach ($pkg in $ManufacturerPrereqs[$mfr].HostPackages) {
        $key = $pkg.command
        if ($hostByCmd.ContainsKey($key)) {
            $hostByCmd[$key].for += $mfr
            # Keyed on the COMMAND so one winget package is installed once,
            # but the stricter probe wins: the entries needing the FULL build
            # test for ffplay, and that must not be lost because another
            # manufacturer contributed the plain-ffmpeg entry first (PAD-92).
            if ($pkg.probe -and -not $hostByCmd[$key].probe) {
                $hostByCmd[$key].probe = $pkg.probe
            }
        } else {
            $copy = $pkg.Clone()
            $copy["for"] = @($mfr)
            $hostByCmd[$key] = $copy
        }
    }
    # PipPackages is optional on a manufacturer entry; default to empty.
    $pipEntries = $ManufacturerPrereqs[$mfr].PipPackages
    if ($pipEntries) {
        foreach ($pkg in $pipEntries) {
            $key = $pkg.probe
            if ($pipByProbe.ContainsKey($key)) {
                $pipByProbe[$key].for += $mfr
            } else {
                $copy = $pkg.Clone()
                $copy["for"] = @($mfr)
                $pipByProbe[$key] = $copy
            }
        }
    }
}

$wslPlan  = @($wslByProbe.Values)
$hostPlan = @($hostByCmd.Values)
$pipPlan  = @($pipByProbe.Values)

# Show the install plan
Write-Host ""
Write-Host "Install plan:" -ForegroundColor Cyan
if ($hostPlan.Count -gt 0) {
    Write-Host "  Host-side (Windows):"
    foreach ($p in $hostPlan) {
        Write-Host ("    - {0,-30} for: {1}" -f $p.label, ($p.for -join ", ")) -ForegroundColor Gray
        Write-Host ("        {0}" -f $p.reason) -ForegroundColor DarkGray
    }
}
if ($wslPlan.Count -gt 0) {
    Write-Host "  WSL framework (required for the WSL packages below):"
    Write-Host "    - WSL2 + Ubuntu                  for: $($selected -join ', ')" -ForegroundColor Gray
    Write-Host "        Linux runtime that the WSL-side tools live in" -ForegroundColor DarkGray
    Write-Host "  WSL-side (inside Ubuntu):"
    foreach ($p in $wslPlan) {
        Write-Host ("    - {0,-30} for: {1}" -f $p.label, ($p.for -join ", ")) -ForegroundColor Gray
        Write-Host ("        {0}" -f $p.reason) -ForegroundColor DarkGray
    }
}
if ($pipPlan.Count -gt 0) {
    Write-Host "  Python packages (pip, installed into the same Python the app uses):"
    foreach ($p in $pipPlan) {
        Write-Host ("    - {0,-30} for: {1}" -f $p.label, ($p.for -join ", ")) -ForegroundColor Gray
        Write-Host ("        {0}" -f $p.reason) -ForegroundColor DarkGray
    }
}
Write-Host ""

$proceed = Read-Host "Proceed with install? (y/n)"
if ($proceed -ne 'y') {
    Write-Host "Cancelled." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
    exit 0
}

# =========================================================================
# 1. Host-side packages (winget)
# =========================================================================
if ($hostPlan.Count -gt 0) {
    $wingetAvailable = $false
    try {
        winget --version 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { $wingetAvailable = $true }
    } catch {}

    foreach ($p in $hostPlan) {
        Write-Step ("Checking {0} on Windows host (for: {1})" -f $p.label, ($p.for -join ", "))
        # Optional per-entry probe: what has to answer for the package to
        # count as installed (defaults to the command itself).
        $probeCmd = $p.command
        if ($p.probe) { $probeCmd = $p.probe }
        $found = [bool](Find-HostTool $probeCmd)
        if ($found) { Write-OK $p.label }

        if (-not $found) {
            if ($wingetAvailable) {
                Write-Host ("  Installing {0} via winget..." -f $p.label) -ForegroundColor Cyan
                # Don't pipe winget through ForEach-Object - that runs every
                # line through PowerShell's string layer and corrupts the
                # encoding of progress bars / status spinners.
                # --disable-interactivity stops winget drawing the box-char
                # progress bars at all (which look fine on Win11 Terminal but
                # render garbled in Win10 conhost).
                winget install --id $p.winget --silent --disable-interactivity `
                    --accept-package-agreements --accept-source-agreements
                $wingetExit = $LASTEXITCODE

                # winget edits PATH in the registry but the running process
                # has a stale copy.  Reload from Machine + User PATH.
                Update-SessionPath

                # Re-probe with a fresh PATH lookup
                $reFound = [bool](Find-HostTool $probeCmd)

                # winget exit codes that mean "package is installed,
                # nothing more to do":
                #   0           = success
                #   -1978335189 = APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE
                #                 ("Found existing package; no newer version
                #                 available" - i.e. already at latest).
                $wingetSuccess = ($wingetExit -eq 0 -or
                                  $wingetExit -eq -1978335189)

                if ($reFound) {
                    Write-Installed $p.label
                } elseif ($wingetSuccess) {
                    Write-Host ("  Installed, but {0} isn't on PATH for THIS shell - open a new terminal to use it." -f $probeCmd) -ForegroundColor Yellow
                    Write-Installed ("{0} (restart shell to pick up PATH)" -f $p.label)
                } else {
                    Write-Host ("  winget exited with code {0}." -f $wingetExit) -ForegroundColor Red
                    Write-HostToolFailed $p
                }
            } else {
                Write-Host "  winget is not available on this PC." -ForegroundColor Yellow
                Write-HostToolFailed $p
            }
        }
    }
}

# =========================================================================
# 2. WSL2 + Ubuntu (only if any WSL packages are needed)
# =========================================================================
$needsWsl = $wslPlan.Count -gt 0
$wslAvailable = $false
$ubuntuFound = $false

if ($needsWsl) {
    # SAY WHICH LINUX, BEFORE ANY VERDICT ABOUT IT.  On a machine with the
    # app's own runtime every check below runs in there, and a summary that
    # does not say so is describing a distro the reader can see in `wsl -l -v`
    # and cannot reconcile with what he is being told.
    if ($script:PadDistro) {
        Write-Host ""
        Write-Host ("  This app brings its own Linux ({0}) and it is installed here." -f $script:PadDistro) -ForegroundColor Cyan
        Write-Host  "  Every check below runs in THAT distro, which is where the app" -ForegroundColor Gray
        Write-Host  "  runs everything - not in this machine's default one.  Normally" -ForegroundColor Gray
        Write-Host  "  there is nothing to install: the tools are baked into the image." -ForegroundColor Gray
        Write-Host ""
    }
    Write-Step "Checking WSL2..."
    $wslAnswers = $false
    try {
        wsl --status 2>&1 | Out-Null
        $wslAnswers = ($LASTEXITCODE -eq 0)
    } catch {}
    # Answering is not the same as able to start a Linux (PAD-1564, PAD-2316):
    # that also takes the Virtual Machine Platform and the hypervisor.  A Linux
    # that does run settles it, whatever Windows says about its features.
    if ($wslAnswers -and (((Test-VmPlatformOn) -and -not (Test-HypervisorOff)) -or
                          (Test-WslHasApt))) {
        $wslAvailable = $true
        Write-OK "WSL2"
    }
    # Set up before and restarted since?  Then the restart is what to look at.
    $wslRestarted = $false
    if (-not $wslAvailable -and (Test-Path -LiteralPath $script:RestartMarker)) {
        $was = (Get-Content -LiteralPath $script:RestartMarker `
            -ErrorAction SilentlyContinue | Select-Object -First 1)
        $now = Get-BootSessionId
        $wslRestarted = [bool]($now -and $was -and $was -ne $now)
    }

    if (-not $wslAvailable -and ($wslAnswers -or $wslRestarted)) {
        # The WSL2-only step names what is under it and off.  Ubuntu comes
        # right below when that is ready now, else with the run after the
        # restart.
        $script:WslSetupCode = 1
        Install-WslPlatform
        if ($script:WslSetupCode -eq 0) { $wslAvailable = $true }
        if ($script:WslSetupCode -eq 3010) { $needsReboot = $true }
    } elseif ($wslAvailable) {
        # WSL2 answers, so any earlier restart-pending state is resolved.
        if (Test-Path -LiteralPath $script:RestartMarker) {
            Remove-Item -LiteralPath $script:RestartMarker -Force `
                -ErrorAction SilentlyContinue
        }
    } else {
        $bootId = Get-BootSessionId
        $pendingSince = $null
        if (Test-Path -LiteralPath $script:RestartMarker) {
            $pendingSince = (Get-Content -LiteralPath $script:RestartMarker `
                -ErrorAction SilentlyContinue | Select-Object -First 1)
        }
        if (Test-VirtualizationDisabled) {
            # No point installing (or waiting on a restart): the VM WSL2
            # boots cannot start until the firmware setting changes.
            Write-VirtualizationBanner
            Write-FAIL "WSL2 + Ubuntu (virtualization disabled in BIOS/UEFI)"
        } elseif ($bootId -and $pendingSince -eq $bootId -and
                  (Test-WslFeatureEnabled)) {
            # Same boot session as the run that installed WSL2: the restart
            # hasn't happened yet, so running `wsl --install` again is a
            # no-op.  Say what's actually missing instead.
            Write-Host "  A previous run already installed WSL2, but Windows has NOT" -ForegroundColor Yellow
            Write-Host "  been restarted since.  WSL2 cannot finish setup until the"  -ForegroundColor Yellow
            Write-Host "  computer restarts (use Restart, not Shut down)."            -ForegroundColor Yellow
            $needsReboot = $true
            Write-SKIP "WSL2 + Ubuntu (waiting on a Windows restart)"
        } else {
            # User already approved the install plan, which listed "WSL2 + Ubuntu"
            # as required.  Just install it - asking again would be a useless
            # confirmation that, if declined, leaves nothing to install.
            if ($bootId -and $pendingSince -eq $bootId) {
                # The marker says this session installed WSL2 and Windows
                # disagrees, which is a marker written by a release that wrote
                # it whether or not the install worked (PAD-164).  Do the
                # install instead of asking for a second pointless restart.
                Write-Host "  A previous run recorded that it installed WSL2 in this Windows" -ForegroundColor Yellow
                Write-Host "  session, but the Windows component is still switched off - so"  -ForegroundColor Yellow
                Write-Host "  that install did not actually happen.  Installing it now"       -ForegroundColor Yellow
                Write-Host "  rather than asking for another restart."                        -ForegroundColor Yellow
            }
            Write-Host "  Installing WSL2 + Ubuntu (this may take several minutes)..." -ForegroundColor Cyan
            $plan = Get-WslInstallPlan
            if ($plan.Stale) {
                # This machine's wsl.exe is older than the release the app
                # pins, so its catalogue cannot install that name (PAD-164).
                # Updating wsl.exe is the fix that keeps the machine on the
                # pinned release; if it changes nothing, the plan below is
                # re-derived and names a release this catalogue does have.
                Write-Host ("  This machine's wsl.exe does not offer {0} - updating wsl.exe first..." -f $PadKnownGoodDistro) -ForegroundColor Yellow
                & wsl --update
                $plan = Get-WslInstallPlan
            }
            if ($plan.Distro -ne $PadKnownGoodDistro) {
                Write-Host ("  Installing {0}: the newest Ubuntu this machine's wsl.exe offers." -f $plan.Distro) -ForegroundColor Yellow
                Write-Host ("  ({0} is the release the app is tested on, and wsl.exe here has no entry for it.)" -f $PadKnownGoodDistro) -ForegroundColor Gray
            }
            & wsl $plan.InstallArgs
            $installExit = $LASTEXITCODE
            $installed   = $plan.Distro

            # ★ THE EXIT CODE IS THE WHOLE POINT OF THIS BLOCK.
            # It used to be thrown away: whatever wsl.exe did, this said
            # [INSTALLED] and asked for a restart.  A machine that rejected
            # the distro name installed NOTHING, was told to restart, came
            # back, and got the same green line again - the reporter had lost
            # count of how many times round he had been (PAD-164).  Every
            # retry below is one the distro step already used; they are here
            # because this branch is the one that runs on a machine with no
            # WSL at all, where Test-WslHasApt cannot answer until the
            # restart has happened and the exit code is the only fact there
            # is.
            if ($installExit -ne 0 -and $plan.WebDownload) {
                Write-Host ("  wsl --install exited with code {0} - retrying with --web-download (skips the Microsoft Store)..." -f $installExit) -ForegroundColor Cyan
                $wslRetryArgs = $plan.InstallArgs + "--web-download"
                & wsl $wslRetryArgs
                $installExit = $LASTEXITCODE
            }
            if ($installExit -ne 0) {
                Write-Host ("  {0} could not be installed (exit {1}) - trying the current Ubuntu instead..." -f $plan.Distro, $installExit) -ForegroundColor Cyan
                & wsl $plan.FallbackArgs
                $installExit = $LASTEXITCODE
                $installed   = "Ubuntu"
            }

            if ($installExit -eq 0) {
                $needsReboot = $true
                Write-Installed ("WSL2 + {0} (restart required)" -f $installed)
                # Remember which boot session did this, so a pre-restart re-run
                # can tell the user the restart is the missing step.
                try {
                    New-Item -ItemType Directory -Force `
                        (Split-Path -Parent $script:RestartMarker) | Out-Null
                    Set-Content -LiteralPath $script:RestartMarker -Value $bootId
                } catch {}
            } else {
                # Nothing was installed, so nothing is waiting on a restart:
                # $needsReboot stays false and no marker is written, or the
                # next run would report "waiting on a Windows restart" about
                # an install that never happened.
                Write-Host ""
                Write-Host "  WSL2 was NOT installed.  wsl.exe's own error text is above and says why." -ForegroundColor Red
                Write-Host "  Restarting Windows will not change this - there is nothing waiting on a restart." -ForegroundColor Yellow
                Write-Host "  Manual routes:" -ForegroundColor Yellow
                Write-Host "    1. In an admin PowerShell window run:   wsl --update" -ForegroundColor Yellow
                Write-Host ("       then:   wsl --install -d {0}" -f $plan.Distro) -ForegroundColor Yellow
                Write-Host "    2. Or see which names this machine accepts:   wsl --list --online" -ForegroundColor Yellow
                Write-Host "       and install one of the Ubuntu entries it lists." -ForegroundColor Yellow
                Write-Host "    3. Or install 'Ubuntu' from the Microsoft Store app, launch it" -ForegroundColor Yellow
                Write-Host "       once to finish its setup, then re-run this installer." -ForegroundColor Yellow
                Write-Host ""
                Write-FAIL ("WSL2 + Ubuntu (wsl --install exit {0}; nothing installed, no restart needed)" -f $installExit)
            }
        }
    }

    Write-Step "Checking for an apt-based WSL distro..."
    if ($wslAvailable -and (Test-WslHasApt)) {
        $ubuntuFound = $true
        if ($script:PadDistro) { Write-OK ("{0} (the app's own Linux)" -f $script:PadDistro) }
        else                   { Write-OK "Ubuntu / apt-based distro" }
    }

    if (-not $ubuntuFound -and $wslAvailable -and -not $needsReboot -and
        (Test-VirtualizationDisabled)) {
        # `wsl --status` answers without booting anything (registry-backed),
        # but REGISTERING a distro boots the WSL2 utility VM - exactly what
        # firmware-disabled virtualization kills with 0x80370102.  This is
        # the state the PAD-21 machine retried across three releases.
        Write-VirtualizationBanner
        Write-FAIL "Ubuntu (virtualization disabled in BIOS/UEFI)"
    } elseif (-not $ubuntuFound -and $wslAvailable -and -not $needsReboot) {
        # ...but "no usable distro" has two very different shapes, and only
        # one of them is "you have not installed one".  A distro that is
        # REGISTERED and no longer starts fails Test-WslHasApt exactly like a
        # machine with nothing installed, and silently installing a second
        # Ubuntu next to it explains none of that to the user whose own distro
        # just stopped working (PAD-113: an in-place release upgrade, after
        # which nothing ran in it).  Say what was found before changing
        # anything, and say the old distro is not being touched.
        #
        # The plan is derived before any of it is printed, because every line
        # below names the release being installed and that is the machine's
        # answer, not this script's constant (PAD-164).
        $plan = Get-WslInstallPlan
        $registered = Get-WslRegisteredDistros
        if ($registered.Count -gt 0) {
            $rn = $registered -join ", "
            Write-Host ""
            Write-Host "  ============================================================" -ForegroundColor Yellow
            Write-Host ("  REGISTERED, BUT NOT ANSWERING: {0}" -f $rn)                   -ForegroundColor Yellow
            Write-Host "  ============================================================" -ForegroundColor Yellow
            Write-Host "  wsl.exe lists that distro, but a command run in it as root"   -ForegroundColor Yellow
            Write-Host "  failed, so no package can be installed there and the app's"   -ForegroundColor Yellow
            Write-Host "  checks fail the same way.  A distro that has stopped"         -ForegroundColor Yellow
            Write-Host "  starting (an upgrade done inside it is the usual cause)"      -ForegroundColor Yellow
            Write-Host "  cannot be repaired from here."                                -ForegroundColor Yellow
            Write-Host "  Installing a SECOND distro alongside it.  The old one is"     -ForegroundColor Gray
            Write-Host "  left exactly as it is, and its files can still be got out"    -ForegroundColor Gray
            Write-Host ("  with:   wsl --export {0} backup.tar" -f $registered[0])      -ForegroundColor Gray
            Write-Host "  The app uses whichever distro WSL calls the default, so if"   -ForegroundColor Gray
            Write-Host ("  it is still red afterwards:   wsl --set-default {0}" -f $plan.Distro) -ForegroundColor Gray
            Write-Host ""
        }
        # Install Ubuntu directly.
        # We let wsl write its output to the console directly (no capture)
        # because PowerShell 5.1's pipeline mangles its UTF-16LE output -
        # and if this fails, the user needs to see wsl's own error text.
        Write-Host ("  Installing {0} into WSL (this may take a few minutes)..." -f $plan.Distro) -ForegroundColor Cyan
        if ($plan.Distro -ne $PadKnownGoodDistro) {
            Write-Host ("  ({0} is the release the app is tested on; this machine's wsl.exe has no entry for it.)" -f $PadKnownGoodDistro) -ForegroundColor Gray
        }
        if (-not $plan.NoLaunch) {
            # This wsl.exe launches Ubuntu's first-run setup itself (its
            # --install has no --no-launch).  Warn before the window opens.
            Write-Host "  Ubuntu may open its first-time setup when the download finishes." -ForegroundColor Yellow
            Write-Host "  If it asks for a UNIX username/password, pick anything you like."  -ForegroundColor Yellow
        }
        $wslInstallArgs = $plan.InstallArgs
        & wsl $wslInstallArgs
        $installExit = $LASTEXITCODE

        # Don't trust the install exit code (ERROR_ALREADY_EXISTS shows
        # up as a non-zero exit but means "already there, all good").
        # Re-test the actual capability we need.
        Start-Sleep -Seconds 2

        if (-not (Test-WslHasApt) -and $installExit -ne 0 -and $plan.WebDownload) {
            # A broken / blocked / signed-out Microsoft Store is the other
            # common way this install dies; --web-download fetches the
            # distro from Microsoft's CDN instead of the Store.
            Write-Host ("  wsl --install exited with code {0} - retrying with --web-download (skips the Microsoft Store)..." -f $installExit) -ForegroundColor Cyan
            $wslRetryArgs = $plan.InstallArgs + "--web-download"
            & wsl $wslRetryArgs
            $installExit = $LASTEXITCODE
            Start-Sleep -Seconds 2
        }

        if (-not (Test-WslHasApt) -and $installExit -ne 0) {
            # The pinned release could not be installed here: no Store entry
            # for that exact name, or a distro already registered under it
            # (the dead one, in the case reported above).  Take whatever
            # Ubuntu is current rather than leave the machine with none - the
            # app works on any apt distro; the pin is which one it is TESTED
            # on, not a requirement.
            Write-Host ("  {0} could not be installed (exit {1}) - trying the current Ubuntu instead..." -f $plan.Distro, $installExit) -ForegroundColor Cyan
            & wsl $plan.FallbackArgs
            $installExit = $LASTEXITCODE
            Start-Sleep -Seconds 2
        }

        if (Test-WslHasApt) {
            $ubuntuFound = $true
            Write-Installed "Ubuntu / apt-based distro"
        } elseif ($installExit -eq 0 -and -not $plan.NoLaunch) {
            # Install succeeded, but this wsl.exe hands registration to
            # Ubuntu's own first-run window - apt only answers once the
            # user finishes creating their UNIX account there.
            Write-Host "  Finish Ubuntu's first-time setup in its own window (create the" -ForegroundColor Yellow
            Write-Host "  username/password it asks for and wait for the green prompt)."  -ForegroundColor Yellow
            Read-Host "  Then come back here and press Enter to continue (also fine if no window appeared)"
            $ubuntuFound = $true
            if (Test-WslHasApt) {
                Write-Installed "Ubuntu / apt-based distro"
            } else {
                Write-Installed "Ubuntu (queued; first boot may still be initializing)"
            }
        } elseif ($installExit -eq 0) {
            # Fresh install + first-boot may still be initializing;
            # trust wsl's success signal.
            $ubuntuFound = $true
            Write-Installed "Ubuntu (queued; first boot may still be initializing)"
        } else {
            # Nothing worked.  wsl.exe printed its own error text above -
            # point at it, and leave routes that don't need this script.
            Write-Host ("  Ubuntu could not be installed automatically (wsl --install exit {0})." -f $installExit) -ForegroundColor Red
            Write-Host "  The error text above, from wsl.exe itself, says why.  Manual routes:" -ForegroundColor Yellow
            Write-Host ("    1. In an admin PowerShell window run:   wsl --install -d {0}" -f $plan.Distro) -ForegroundColor Yellow
            Write-Host "       Create the username/password it asks for, type exit at the"      -ForegroundColor Yellow
            Write-Host "       Ubuntu prompt, then re-run this installer."                      -ForegroundColor Yellow
            Write-Host "    2. Or install 'Ubuntu' from the Microsoft Store app, launch it"     -ForegroundColor Yellow
            Write-Host "       once to finish its setup, then re-run this installer."           -ForegroundColor Yellow
            Write-FAIL ("Ubuntu (wsl --install exit {0}; manual: wsl --install -d {1})" -f $installExit, $plan.Distro)
        }
    } elseif ($needsReboot -and -not $ubuntuFound) {
        Write-SKIP "Ubuntu (will install after the Windows restart)"
    } elseif (-not $wslAvailable) {
        Write-SKIP "Ubuntu (WSL2 not available yet)"
    }

    if ($wslAvailable -and $ubuntuFound) { Set-WslOrdinaryUser; Disable-WslTimesyncd }

    # --- Is that distro WSL 2? -------------------------------------------
    # Only asked when something in the plan loop-mounts an image (Stern's
    # file growth, every JJP flow): those are the features WSL 1 cannot do
    # at all, and the ONLY fix is converting the distro.  Reporting the
    # tools green here while the app reported WSL2 missing is the loop this
    # check exists to break (PAD-73).
    $loopNeeded = @($wslPlan | Where-Object { $_.probe -eq "losetup" }).Count -gt 0
    if ($loopNeeded -and $wslAvailable -and $ubuntuFound) {
        if ($script:PadDistro) {
            Write-Step ("Checking the WSL version of {0}..." -f $script:PadDistro)
        } else {
            Write-Step "Checking the WSL version of the default distro..."
        }
        $def = Get-WslDefaultDistro $script:PadDistro
        if ($null -eq $def) {
            Write-Host "  Could not read 'wsl -l -v' - skipping the version check." -ForegroundColor Yellow
        } elseif ($def.Version -ge 2) {
            Write-OK ("WSL 2 ({0})" -f $def.Name)
        } else {
            $dn = $def.Name
            Write-Host ""
            Write-Host "  ============================================================" -ForegroundColor Yellow
            Write-Host ("  '{0}' IS REGISTERED AS WSL 1" -f $dn)                        -ForegroundColor Yellow
            Write-Host "  ============================================================" -ForegroundColor Yellow
            Write-Host "  WSL 1 has no loop devices, so it cannot mount a card or game" -ForegroundColor Yellow
            Write-Host "  image no matter which packages are installed.  This is why"   -ForegroundColor Yellow
            Write-Host "  the app keeps reporting WSL2 as missing while this installer" -ForegroundColor Yellow
            Write-Host "  reports everything as already installed.  Converting the"     -ForegroundColor Yellow
            Write-Host "  distro is the fix - nothing needs reinstalling."               -ForegroundColor Yellow
            Write-Host ("  Manual command:   wsl --set-version {0} 2" -f $dn)           -ForegroundColor Yellow
            Write-Host ""
            Write-Host "  The conversion rewrites the distro's disk and can run for"    -ForegroundColor Gray
            Write-Host "  several minutes.  Close anything using WSL before saying yes." -ForegroundColor Gray
            $ans = Read-Host ("  Convert {0} to WSL 2 now? (y/N)" -f $dn)
            if ($ans -match '^\s*y') {
                Write-Host "  Shutting WSL down..." -ForegroundColor Cyan
                & wsl --shutdown
                Write-Host ("  Converting {0} - do not close this window..." -f $dn) -ForegroundColor Cyan
                & wsl --set-version $dn 2
                $after = Get-WslDefaultDistro
                if ($after -and $after.Version -ge 2) {
                    Write-Installed ("WSL 2 (converted {0})" -f $dn)
                } else {
                    Write-Host "  The conversion did not finish.  wsl.exe's own error text is above." -ForegroundColor Red
                    Write-FAIL ("WSL 2 (conversion of {0} did not complete; manual: wsl --set-version {0} 2)" -f $dn)
                }
            } else {
                Write-FAIL ("WSL 2 (default distro {0} is WSL 1; run: wsl --set-version {0} 2)" -f $dn)
            }
        }
    }
}

# =========================================================================
# 2b. The repair for an apt that says no -- which the app already owns
# =========================================================================
# See the long note at the call site, below the package loop.  In short: the
# emulator rig ships beside this installer and its setupfix.sh is the app's
# one implementation of "get this package onto this Ubuntu, and if you cannot,
# say why in terms of facts rather than guesses".  These two functions are how
# a prerequisites run reaches it.

function Get-RigSetupFix {
    # Installed layout: this script is {app}\install_prerequisites.ps1 and
    # pinball_decryptor.iss puts the rig at {app}\tools\spike2_emu.  Source
    # checkout: this script is in installer\, so the rig is one level up.
    # Both, because the installer is run from both.
    $candidates = @(
        (Join-Path $PSScriptRoot "tools\spike2_emu\setupfix.sh"),
        (Join-Path $PSScriptRoot "..\tools\spike2_emu\setupfix.sh")
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c) {
            return (Resolve-Path -LiteralPath $c).Path
        }
    }
    return $null
}

function Repair-WslPackages($failed) {
    # The apt names, not the labels: "gcc + libc6-dev" is one line here and
    # two packages to apt, and several entries are like that.
    $names = @()
    foreach ($p in $failed) { $names += ($p.pkg -split '\s+') }
    $names = @($names | Where-Object { $_ } | Select-Object -Unique)

    Write-Step ("apt could not install: {0}" -f ($names -join ", "))

    $fix = Get-RigSetupFix
    if (-not $fix) {
        Write-Host ("  The repair step (tools\spike2_emu\setupfix.sh) is not " +
            "beside this installer, so this run cannot go further than apt " +
            "did.") -ForegroundColor Yellow
        Write-Host ("  Run this in Ubuntu to see apt's own reason:  sudo " +
            "apt-get install {0}" -f ($names -join " ")) -ForegroundColor Yellow
        return
    }

    Write-Host ""
    Write-Host "  There is more the app can do about that than apt can, and it" -ForegroundColor Cyan
    Write-Host "  is what the Emulate tab's 'Set up emulator...' button runs:" -ForegroundColor Cyan
    Write-Host "    * refresh the package index and try again, one at a time" -ForegroundColor Gray
    Write-Host "    * if this Ubuntu has its 'universe' component switched off" -ForegroundColor Gray
    Write-Host "      (that is where qemu-user-static and ffmpeg live), turn it on" -ForegroundColor Gray
    Write-Host "    * for a package this release does not publish at all, fetch" -ForegroundColor Gray
    Write-Host "      that one file from Ubuntu 24.04 - only ever a package that" -ForegroundColor Gray
    Write-Host "      depends on nothing, which is checked before it is installed" -ForegroundColor Gray
    Write-Host "    * and if none of that works, say which of those it was" -ForegroundColor Gray
    Write-Host "  It changes nothing else and needs no password." -ForegroundColor Gray
    Write-Host ""
    $go = Read-Host "  Try that now? [Y/n]"
    if ($go) { $go = $go.Trim().ToLower() }
    if ($go -and $go -ne "y" -and $go -ne "yes") {
        Write-Host "  Skipped." -ForegroundColor Yellow
        return
    }

    $wslFix = wsl @script:PadWslArgs -u root -e wslpath -a "$fix"
    if ($wslFix) { $wslFix = "$wslFix".Trim() }
    if (-not $wslFix) {
        Write-Host "  Could not reach the repair script from inside WSL." -ForegroundColor Yellow
        return
    }
    wsl @script:PadWslArgs -u root -e bash $wslFix --packages $names 2>&1 |
        ForEach-Object { Write-Host "    $_" }

    # RE-PROBED, not trusted.  The script's own exit status answers for apt;
    # this answers the question the summary is about, which is whether the
    # TOOL is there now - the same distinction the gcc/libc6-dev entry above
    # exists for.
    foreach ($p in $failed) {
        if (Test-WslPkg $p) {
            Write-Host ("  [INSTALLED] {0}" -f $p.label) -ForegroundColor Green
            $rows = @($script:results |
                Where-Object { $_.Name -eq $p.label -and $_.Status -eq "Missing" })
            if ($rows.Count -gt 0) { $rows[-1].Status = "Installed" }
        }
    }
}

# =========================================================================
# 3. WSL-side packages (apt)
# =========================================================================
if ($wslPlan.Count -gt 0) {
    if ($wslAvailable -and $ubuntuFound) {
        Write-Step "Refreshing apt indexes (one-time)..."
        wsl @script:PadWslArgs -u root -- bash -c "apt-get update -qq" 2>&1 |
            ForEach-Object { Write-Host "    $_" }

        # A package with a probeCmd is tested by running that command
        # instead of a PATH lookup — some packages (gcc) are on PATH while
        # still being unusable, so "is the binary there" is the wrong test.
        #
        # `bash -c "command -v"`, NOT `wsl -- which`.  Two reasons, both of
        # which have already cost a report here: `wsl -- <prog>` runs with no
        # shell and therefore with WSL's appended WINDOWS PATH on it, which is
        # the traversal that made the GDRE probe fail intermittently on a
        # machine that had it; and `which` is a program, from debianutils, that
        # a slim distro image need not have at all — on one of those EVERY
        # package here would report missing.  `command -v` is a shell builtin
        # and is what the emulator rig's own probe uses (setupcheck.sh's
        # _have), so the installer and the Emulate tab now answer this question
        # the same way instead of two ways that can disagree.
        function Test-WslPkg($p) {
            try {
                if ($p.probeCmd) {
                    wsl @script:PadWslArgs -u root -- bash -c "$($p.probeCmd)" 2>&1 | Out-Null
                } else {
                    wsl @script:PadWslArgs -u root -- bash -c "command -v $($p.probe)" 2>&1 |
                        Out-Null
                }
                return ($LASTEXITCODE -eq 0)
            } catch {
                return $false
            }
        }

        $wslFailed = @()
        foreach ($p in $wslPlan) {
            Write-Step ("Checking {0} in WSL (for: {1})" -f $p.label, ($p.for -join ", "))
            $found = Test-WslPkg $p
            if ($found) { Write-OK $p.label }

            if (-not $found) {
                Write-Host ("  Installing {0}..." -f $p.label) -ForegroundColor Cyan
                $cmd = "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq " + $p.pkg
                wsl @script:PadWslArgs -u root -- bash -c $cmd 2>&1 | ForEach-Object { Write-Host "    $_" }
                if (Test-WslPkg $p) { Write-Installed $p.label }
                else                { Write-FAIL $p.label; $wslFailed += $p }
            }
        }

        # ------------------------------------------------------------------
        # ...AND WHAT TO DO WHEN apt WOULD NOT, which until now was nothing.
        #
        # A red MISSING was the end of it.  That is the whole of what a
        # Windows tester had to go on in September 2026 - "I installed
        # everything but the qemu-user-static is missing" (PAD-104) - and it
        # is not even a diagnosis: apt refusing a package because Ubuntu keeps
        # it in a component this distro has switched off is a completely
        # different fault from a download that failed, it is knowable, and one
        # of the two has a repair.
        #
        # ALL OF THAT ALREADY EXISTS, in tools\spike2_emu\setupfix.sh, which
        # the Emulate tab's "Set up emulator..." button runs: refresh the
        # index, turn `universe` on when that is why, install one at a time,
        # and for the one package that Depends on nothing, fetch it from an
        # Ubuntu that publishes it.  It ships beside this installer.  So this
        # hands it the packages rather than growing a second, weaker copy of
        # that knowledge in PowerShell - the rig's oldest rule is that two
        # scripts answering one question is how they start disagreeing.
        #
        # NAMED, NOT IMPLIED: it is given the packages that actually failed,
        # so a JJP user whose partclone would not install is helped without
        # 133 MB of ARM emulator arriving on his PC as a side effect.
        if ($wslFailed.Count -gt 0) {
            Repair-WslPackages $wslFailed
        }
    } else {
        foreach ($p in $wslPlan) {
            Write-SKIP ("{0} (WSL/Ubuntu not available yet)" -f $p.label)
        }
    }
}

# =========================================================================
# 4. Per-mfr custom post-install steps
# =========================================================================
function Install-GdreTools {
    Write-Step "Installing GDRE Tools (Godot RE Tools) inside WSL..."
    if (-not ($wslAvailable -and $ubuntuFound)) {
        Write-SKIP "GDRE Tools (WSL/Ubuntu not available yet)"
        return
    }
    # Check if it's already installed.
    wsl @script:PadWslArgs -u root -- bash -c "test -x /opt/gdre_tools/gdre_tools.x86_64" *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-OK "GDRE Tools (already installed at /opt/gdre_tools)"
        return
    }
    # The install logic lives in install_gdre.sh — a real shell script
    # (pinned to LF via .gitattributes) shared verbatim with the Linux
    # installer.  We hand WSL the file directly instead of piping an
    # embedded here-string: the old here-string approach glued a UTF-8
    # BOM onto line 1 and left CRLFs that broke the script's heredoc.
    $gdreSh = Join-Path $PSScriptRoot "install_gdre.sh"
    if (-not (Test-Path -LiteralPath $gdreSh)) {
        Write-FAIL "GDRE Tools (install_gdre.sh missing beside the installer)"
        return
    }
    $wslSh = (wsl @script:PadWslArgs -u root -e wslpath -a "$gdreSh").Trim()
    wsl @script:PadWslArgs -u root -e bash $wslSh 2>&1 | ForEach-Object { Write-Host "    $_" }
    wsl @script:PadWslArgs -u root -- bash -c "test -x /usr/local/bin/gdre_tools" *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-Installed "GDRE Tools (wrapper at /usr/local/bin/gdre_tools)"
    } else {
        Write-FAIL "GDRE Tools"
    }
}

foreach ($mfr in $selected) {
    $custom = $ManufacturerPrereqs[$mfr].Custom
    if ($custom) {
        foreach ($step in $custom) {
            switch ($step) {
                "InstallGdreTools" { Install-GdreTools }
                default            { Write-SKIP "Unknown custom step: $step" }
            }
        }
    }
}

# =========================================================================
# Pip packages -- installed into the same Python that runs the app.
# =========================================================================
# We use `python -m pip install` rather than calling `pip` directly so
# the package lands in the right interpreter's site-packages.  The
# Windows app bundles an embeddable Python (with pip) at {app}\python\;
# we install into that one so the app's `python:` prereq probe — which
# checks the interpreter the app actually runs on — finds the package.
if ($pipPlan.Count -gt 0) {
    # Prefer the bundled interpreter beside this installer.  A packaged
    # install has no `python` on PATH at all (that is what silently
    # skipped faster-whisper), and a system `python`, if present, is
    # the wrong interpreter.  PATH is only a fallback for running from
    # source, where there is no bundled Python.
    $pythonCmd = $null
    $pipTarget = $null
    $bundledPython = Join-Path $PSScriptRoot "python\python.exe"
    if (Test-Path -LiteralPath $bundledPython) {
        $pythonCmd = $bundledPython
        $pipTarget = Join-Path $PSScriptRoot "python\Lib\site-packages"
    } else {
        foreach ($cand in @("python", "python3", "py")) {
            try {
                & $cand --version 2>&1 | Out-Null
                if ($LASTEXITCODE -eq 0) { $pythonCmd = $cand; break }
            } catch {}
        }
    }
    if (-not $pythonCmd) {
        foreach ($p in $pipPlan) {
            Write-Host ("No Python found -- skipping pip install of {0}." -f $p.label) -ForegroundColor Yellow
            Write-SKIP $p.label
        }
    } else {
        foreach ($p in $pipPlan) {
            Write-Step ("Checking pip package {0} (for: {1})" -f $p.label, ($p.for -join ", "))
            $importCheck = "import importlib, sys; sys.exit(0 if importlib.util.find_spec('$($p.probe)') else 1)"
            & $pythonCmd -c $importCheck 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) {
                Write-OK $p.label
            } else {
                Write-Host ("  Installing {0} via {1} -m pip install..." -f $p.label, $pythonCmd) -ForegroundColor Cyan
                if ($pipTarget) {
                    # Bundled Python: install into its site-packages
                    # explicitly, the same way build.ps1 seeds the bundle.
                    & $pythonCmd -m pip install --no-warn-script-location --target $pipTarget $p.pkg
                } else {
                    & $pythonCmd -m pip install --upgrade $p.pkg
                }
                if ($LASTEXITCODE -eq 0) {
                    Write-Installed $p.label
                } else {
                    Write-Host ("  pip install failed (exit {0})." -f $LASTEXITCODE) -ForegroundColor Red
                    Write-Host ("  Manual install: {0} -m pip install {1}" -f $pythonCmd, $p.pkg) -ForegroundColor Yellow
                    Write-FAIL $p.label
                }
            }
        }
        if ($pipTarget) {
            # The installer runs elevated.  Packages pip writes under
            # Program Files — and sometimes the bundled Python tree
            # itself — can carry ACLs the normal-user app process cannot
            # read, so importing faster_whisper *or one of its deps*
            # (e.g. typing_extensions) fails at runtime with
            # [Errno 13] Permission denied.
            #
            # A plain `/grant Users:RX` (the v0.6.3 attempt) only ADDS an
            # allow ACE; it cannot override a stray DENY ACE or repair
            # broken ACL inheritance.  `/reset` is decisive: it strips
            # every explicit ACE from each file so the whole tree
            # re-inherits the parent ACL — Program Files grants the Users
            # group read+execute by default.  We then add an explicit
            # Users (SID S-1-5-32-545) read+execute grant as a
            # belt-and-suspenders guard for hardened systems whose
            # Program Files ACL is non-standard.  Run unconditionally —
            # this also repairs an install whose perms are already wrong,
            # which the find_spec check above cannot detect.
            $pythonDir = Split-Path -Parent $bundledPython
            Write-Step "Fixing bundled-Python file permissions..."
            $aclOut = @()
            $aclOut += & icacls $pythonDir /reset /T /C /Q 2>&1
            $aclOut += & icacls $pythonDir /grant '*S-1-5-32-545:(OI)(CI)RX' `
                /T /C /Q 2>&1
            $aclFail = $aclOut | Where-Object {
                $_ -match 'Failed processing' -and
                $_ -notmatch 'Failed processing 0 ' }
            if ($aclFail) {
                Write-Host ("  icacls reported errors: {0}" -f `
                    ($aclFail -join '; ')) -ForegroundColor Yellow
            } else {
                Write-Host ("  [OK] Users group can now read the bundled " +
                    "Python packages.") -ForegroundColor Green
            }
        }
    }
}

# =========================================================================
# Summary
# =========================================================================
Write-Host "`n"
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Prerequisites Summary"                                       -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
foreach ($r in $results) {
    $color = switch ($r.Status) {
        "OK"        { "Green" }
        "Installed" { "Green" }
        "Missing"   { "Red" }
        "Skipped"   { "Yellow" }
        default     { "White" }
    }
    Write-Host ("  {0,-40} {1}" -f $r.Name, $r.Status) -ForegroundColor $color
}

if ($needsReboot) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Yellow
    Write-Host "  A RESTART IS REQUIRED to finish WSL2 setup."                -ForegroundColor Yellow
    Write-Host "  (Use Restart - with Fast Startup, Shut down is not the"     -ForegroundColor Yellow
    Write-Host "  same thing.)  After Windows restarts, open the Start Menu"  -ForegroundColor Yellow
    Write-Host "  and run:"                                                   -ForegroundColor Yellow
    Write-Host ""
    Write-Host "      Pinball Asset Decryptor  >  Install Prerequisites"      -ForegroundColor White
    Write-Host ""
    Write-Host "  to install the remaining WSL packages.  (Re-running the"    -ForegroundColor Yellow
    Write-Host "  setup .exe with 'Install prerequisites' ticked works too.)" -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Yellow
    $reboot = Read-Host "  Restart now? (y/n)"
    if ($reboot -eq 'y') { Restart-Computer -Force }
} else {
    $missing = ($results | Where-Object { $_.Status -eq "Missing" }).Count
    $skipped = ($results | Where-Object { $_.Status -eq "Skipped" }).Count
    if ($missing -eq 0 -and $skipped -eq 0) {
        Write-Host "`n  All prerequisites for the selected manufacturer(s) are installed." -ForegroundColor Green
    } elseif ($skipped -gt 0) {
        Write-Host "`n  Some prerequisites were skipped - re-run any time." -ForegroundColor Yellow
    }
}

Write-Host ""
Read-Host "Press Enter to exit"
