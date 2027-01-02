<#
.SYNOPSIS
    Build the Windows installer for Pinball Asset Decryptor.

.DESCRIPTION
    Downloads a Python embeddable distribution that matches the local
    Python version, pip-installs the runtime dependencies into the
    bundle (the UI is a web page in an Edge WebView2 window, so no
    tkinter is bundled), then compiles the Inno Setup installer (.exe).

.NOTES
    Prerequisites:
    - Python 3.10+ installed locally (its version picks the embeddable)
    - Inno Setup 6 (https://jrsoftware.org/isinfo.php)
    - Internet access (downloads the Python embeddable + pip + deps)
#>

param(
    [string]$InnoSetupPath = "",
    # PAD-1581: a folder that keeps the bundled Python between builds.  The
    # embeddable + get-pip + the pinned deps are ~50 s of the release job's
    # ~3 minutes and come out the same for every release that changes only the
    # app's own files, so the release workflow restores this folder from
    # actions/cache and passes it here.  It holds python\ (the bundle as it is
    # right after the deps install) and key.txt (the fingerprint it was made
    # from); a fingerprint that does not match is rebuilt.  The folder is
    # CONSUMED on a hit (moved into build\, not copied).  Empty = no cache.
    [string]$PythonCache = "",
    # PAD-1700: make (or check) the -PythonCache bundle and stop - no app
    # files, no Inno Setup.  The release-caches workflow runs this on main:
    # a release runs on its v* tag, and a tag's run can restore only caches
    # saved on that tag or on main, so a bundle saved by a release was never
    # found by the next one.
    [switch]$PythonCacheOnly
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$BuildDir = Join-Path $ScriptDir "build"

# --- Detect the local Python version --------------------------------------
Write-Host "Detecting local Python installation..." -ForegroundColor Cyan
try {
    $pyInfo = python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Python not found" }
    $pyLines = @($pyInfo -split "`n" | ForEach-Object { $_.Trim() })
    $PythonVersion = $pyLines[0]
} catch {
    Write-Error "Python is required to build the installer. Install Python 3.10+ from python.org."
    exit 1
}

$pyMajorMinor = ($PythonVersion -split '\.')[0..1] -join ''  # e.g. "312"
Write-Host "  Python version: $PythonVersion (python$pyMajorMinor)" -ForegroundColor Green

# --- Locate Inno Setup compiler -------------------------------------------
if (-not $InnoSetupPath) {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $InnoSetupPath = $c; break }
    }
}
if ($PythonCacheOnly -and -not $PythonCache) {
    Write-Error "-PythonCacheOnly needs -PythonCache"
    exit 1
}
if (-not $PythonCacheOnly -and (-not $InnoSetupPath -or -not (Test-Path $InnoSetupPath))) {
    Write-Error "Inno Setup compiler (ISCC.exe) not found. Install Inno Setup 6 or pass -InnoSetupPath."
    exit 1
}
Write-Host "Using Inno Setup: $InnoSetupPath" -ForegroundColor Cyan

# --- Read version from pinball_decryptor/__init__.py ----------------------
$initFile = Join-Path $ProjectDir "pinball_decryptor\__init__.py"
$versionLine = Get-Content $initFile | Where-Object { $_ -match '__version__\s*=\s*"([^"]+)"' }
if ($versionLine -match '"([^"]+)"') {
    $AppVersion = $Matches[1]
} else {
    Write-Error "Could not read __version__ from $initFile"
    exit 1
}
Write-Host "Building version: $AppVersion" -ForegroundColor Cyan

# --- Clean and create build directory -------------------------------------
if (Test-Path $BuildDir) {
    Write-Host "Cleaning previous build..." -ForegroundColor Yellow
    Remove-Item -Recurse -Force $BuildDir
}
New-Item -ItemType Directory -Path $BuildDir | Out-Null
$PythonDir = Join-Path $BuildDir "python"
New-Item -ItemType Directory -Path $PythonDir | Out-Null

# --- Bundled Python from the cache (PAD-1581) -----------------------------
# The fingerprint is everything the steps below read: the Python version, the
# three pinned requirement lists and this script.  get-pip/setuptools/wheel
# are not pinned, so a hit keeps the ones the cache was made with; the
# release workflow's cache key rolls over each month to pick up new ones.
$pthFile = Join-Path $PythonDir "python${pyMajorMinor}._pth"
$pythonExe = Join-Path $PythonDir "python.exe"
$sitePackages = Join-Path $PythonDir "Lib\site-packages"
$cacheHit = $false
if ($PythonCache) {
    $fpParts = @("python=$PythonVersion")
    foreach ($f in @($MyInvocation.MyCommand.Path,
                     (Join-Path $ProjectDir "requirements/requirements.txt"),
                     (Join-Path $ProjectDir "requirements/requirements-windows.txt"),
                     (Join-Path $ProjectDir "requirements/requirements-ui.txt"))) {
        $fpParts += "$(Split-Path -Leaf $f)=$((Get-FileHash -Algorithm SHA256 $f).Hash)"
    }
    $fingerprint = $fpParts -join "`n"
    $cacheKeyFile = Join-Path $PythonCache "key.txt"
    $cachePython = Join-Path $PythonCache "python"
    if ((Test-Path $cacheKeyFile) -and (Test-Path (Join-Path $cachePython "python.exe")) -and
            ((Get-Content $cacheKeyFile -Raw) -eq $fingerprint)) {
        Write-Host "`nBundled Python from the cache ($PythonCache) - no download, nothing for pip to fetch" -ForegroundColor Cyan
        Remove-Item -Recurse -Force $PythonDir
        try {
            Move-Item -Path $cachePython -Destination $PythonDir -ErrorAction Stop
        } catch {
            Copy-Item -Path $cachePython -Destination $PythonDir -Recurse -Force
        }
        $cacheHit = $true
    } elseif (Test-Path $PythonCache) {
        Write-Host "`nBundled Python cache is for other inputs - rebuilding it" -ForegroundColor Yellow
        Remove-Item -Recurse -Force $PythonCache
    }
}

if (-not $cacheHit) {
    # --- Download Python embeddable zip ---------------------------------------
    $embedUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
    $embedZip = Join-Path $BuildDir "python-embed.zip"

    Write-Host "`nDownloading Python $PythonVersion embeddable zip..." -ForegroundColor Cyan
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $embedUrl -OutFile $embedZip -UseBasicParsing

    Write-Host "Extracting embeddable zip..." -ForegroundColor Cyan
    Expand-Archive -Path $embedZip -DestinationPath $PythonDir -Force

    $libDir = Join-Path $PythonDir "Lib"
    if (-not (Test-Path $libDir)) { New-Item -ItemType Directory -Path $libDir | Out-Null }

    # --- Enable import site, install pip + deps ------------------------------
    Write-Host "`nInstalling pip and dependencies into bundled Python..." -ForegroundColor Cyan
    $pthFile = Join-Path $PythonDir "python${pyMajorMinor}._pth"
    if (-not (Test-Path $pthFile)) {
        Write-Error "Could not find $pthFile"
        exit 1
    }

    # Uncomment 'import site' so pip works
    $pthRaw = Get-Content $pthFile -Raw
    $pthRaw = $pthRaw -replace '#\s*import site', 'import site'
    Set-Content -Path $pthFile -Value $pthRaw -Encoding ASCII -NoNewline

    $getPipUrl = "https://bootstrap.pypa.io/get-pip.py"
    $getPipFile = Join-Path $BuildDir "get-pip.py"
    Invoke-WebRequest -Uri $getPipUrl -OutFile $getPipFile -UseBasicParsing

    # get-pip.py from 2026-11 runs its bundled pip as "python <tmp>\pip install",
    # and pip refuses to modify itself on Windows when argv[0] is named "pip".
    # Run the same bundled pip through runpy instead (a no-op once upstream fixes it).
    $getPipRaw = Get-Content $getPipFile -Raw
    $getPipRaw = $getPipRaw.Replace(
        'command.append(os.path.join(tmpdir, "pip"))',
        'command += ["-c", "import runpy,sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module(''pip'', run_name=''__main__'', alter_sys=True)", tmpdir]')
    Set-Content -Path $getPipFile -Value $getPipRaw -Encoding UTF8 -NoNewline

    $pythonExe = Join-Path $PythonDir "python.exe"
    & $pythonExe $getPipFile --no-warn-script-location 2>&1 | ForEach-Object { Write-Host "    $_" }
    if ($LASTEXITCODE -ne 0) { Write-Error "Failed to install pip"; exit 1 }

    $sitePackages = Join-Path $PythonDir "Lib\site-packages"
    & $pythonExe -m pip install --no-warn-script-location --target $sitePackages setuptools wheel 2>&1 | ForEach-Object { Write-Host "    $_" }

    # Runtime deps bundled into the app's isolated embeddable Python.  This MUST
    # install the FULL runtime set from requirements/requirements.txt (Pillow / zstandard /
    # pycryptodome / numpy / unicorn / capstone) -- the app uses ONLY this bundled
    # interpreter (its ._pth sandboxes it from any system Python), so anything
    # missing here is missing for the user with no fix: a manual `pip install` into
    # their own Python is invisible to the app.  That's exactly what bit a
    # fresh-install user whose system pip reported "already satisfied" while the
    # app still showed the Stern deps (unicorn/capstone/numpy) missing.  The extras
    # below aren't in requirements/requirements.txt: UnityPy/fsb5/pyogg power Spooky's Unity
    # asset extraction; imageio-ffmpeg bundles a real ffmpeg.exe so Replace
    # Audio/Video format conversion + resampling work out of the box, with no
    # system install or PATH hunting -- find_ffmpeg() falls back to it and
    # ensure_bundled_ffmpeg_on_path() shims it onto PATH at startup (the same way
    # the Mac/Linux builds already bundle it; this closes the "ffmpeg not found"
    # warning on the Stern/other tabs on a fresh Windows install).  faster-whisper
    # (Auto-name call-outs) stays an on-demand "Install Missing" item on Windows --
    # it works there (bundled Python + a functional elevated installer), so it's
    # kept out of the base installer for size; Mac/Linux bundle it because their
    # frozen apps can't install it later.  sounddevice is the Spike 2 emulator's
    # SPEAKER, and it is here rather than in requirements/requirements.txt because only this
    # platform can use it: a WSL run serves the guest's PCM to a Windows Python
    # that opens the sound device directly, because WSLg's own audio hop is
    # measurably damaged (+16 dB of error).  Shipping it means a fresh install has
    # good sound with nothing asked of the user -- PAD-95's reporter had no Python
    # of his own at all, so the pip command the app used to print named a program
    # (`py`) his PC did not have.  Existing installs pick it up through
    # install_prerequisites.ps1's Stern pip list.
    # The two lists are FILES, not an array typed in here: this same set was
    # written out inline in five places (three release jobs, build_linux.sh,
    # build_macos.sh and this line), which is how a dependency gets added to the
    # app on one platform only.  Both files pin exact versions - see their headers.
    $reqFile = Join-Path $ProjectDir "requirements/requirements.txt"
    $winFile = Join-Path $ProjectDir "requirements/requirements-windows.txt"
    $uiFile = Join-Path $ProjectDir "requirements/requirements-ui.txt"
    Write-Host "  Installing pinned deps from requirements/requirements.txt + requirements/requirements-windows.txt + requirements/requirements-ui.txt..."
    $ErrorActionPreference = "Continue"
    & $pythonExe -m pip install --no-warn-script-location --target $sitePackages -r $reqFile -r $winFile -r $uiFile 2>&1 | ForEach-Object { Write-Host "    $_" }
    $ErrorActionPreference = "Stop"
    if ($LASTEXITCODE -ne 0) { Write-Error "Failed to install pip dependencies"; exit 1 }
    Write-Host "  Dependencies installed successfully" -ForegroundColor Green

    if ($PythonCache) {
        # Saved as it stands now: what follows (the C++ runtime, the final
        # ._pth, the smoke tests) runs on every build, hit or miss.
        Write-Host "  Keeping the bundled Python for the next build in $PythonCache"
        New-Item -ItemType Directory -Force -Path $PythonCache | Out-Null
        Copy-Item -Path $PythonDir -Destination $cachePython -Recurse -Force
        Set-Content -Path $cacheKeyFile -Value $fingerprint -Encoding UTF8 -NoNewline
    }
}

if ($PythonCacheOnly) {
    if ($cacheHit) { Write-Host "Bundled Python cache was already current" -ForegroundColor Green }
    else { Write-Host "Bundled Python cache made in $PythonCache" -ForegroundColor Green }
    exit 0
}

# --- Visual C++ runtime, app-local ----------------------------------------
# The embeddable zip carries vcruntime140(_1).dll but not the C++ library
# MSVCP140.dll, and the native wheels need it: ctranslate2 (Auto-name
# call-outs), onnxruntime, astc_encoder and UnityPy's boost module all import
# it.  A PC with the Visual C++ Redistributable has it in System32 so nothing
# showed - but a clean one does not, and there "import faster_whisper" died
# with "Could not find module ...ctranslate2.dll (or one of its
# dependencies)" while the prerequisite list read all green (PAD-821).
# Copied next to python.exe, the application directory every extension and
# ctypes.CDLL load searches first.  The vcruntime pair is taken from the same
# set so the C++ library never runs on an older vcruntime than it was built
# against (newer is backward compatible; the embeddable's is replaced).
$vcDlls = @("vcruntime140.dll", "vcruntime140_1.dll",
            "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
            "msvcp140_codecvt_ids.dll")   # Make a picture's program (PAD-2463)
$vcSrc = Join-Path $env:SystemRoot "System32"
Write-Host "`nBundling the Visual C++ runtime from $vcSrc..." -ForegroundColor Cyan
foreach ($dll in $vcDlls) {
    $src = Join-Path $vcSrc $dll
    if (-not (Test-Path $src)) {
        Write-Error "$dll not found in $vcSrc - install the Visual C++ 2015-2022 Redistributable (x64) on the build machine."
        exit 1
    }
    Copy-Item -Path $src -Destination (Join-Path $PythonDir $dll) -Force
    Write-Host ("  {0} {1}" -f $dll, (Get-Item $src).VersionInfo.FileVersion)
}

# --- Patch python3XX._pth for final layout --------------------------------
# The bundled python.exe lives in <app>\python\, so '..' makes the
# pinball_decryptor package (one level up) importable.
$pthContent = @(
    "python${pyMajorMinor}.zip",
    ".",
    "./Lib",
    "./Lib/site-packages",
    "..",
    "import site"
)
$pthContent -join "`r`n" | Set-Content -Path $pthFile -Encoding ASCII -NoNewline

# --- PAD Key Server.exe and PAD Pages.exe ---------------------------------
# pythonw.exe under the JJP key server's own name and key icon (PAD-1949):
# Windows names a tray icon after the program that owns it, and pythonw.exe
# says "Python", so the key server showed as "Python" in Settings > Taskbar.
# The same script makes PAD Pages.exe, PAD in the tray (PAD-2776).
# Run by path: the script needs only the standard library, and the bundled
# Python's ._pth keeps the project folder off its path.
Write-Host "`nMaking PAD Key Server.exe and PAD Pages.exe..." -ForegroundColor Cyan
$keyScript = Join-Path $ProjectDir "pinball_decryptor\keyserver\winexe.py"
$keyExe = & $pythonExe $keyScript $PythonDir 2>&1
$keyExit = $LASTEXITCODE
if ($keyExit -ne 0 -or -not (Test-Path (Join-Path $PythonDir "PAD Key Server.exe")) -or
        -not (Test-Path (Join-Path $PythonDir "PAD Pages.exe"))) {
    Write-Error "Could not make PAD Key Server.exe and PAD Pages.exe: $keyExe"
    exit 1
}
Write-Host "  $keyExe" -ForegroundColor Green

# --- Smoke tests ----------------------------------------------------------
Write-Host "`nSmoke testing the bundled Python..." -ForegroundColor Cyan
$testDeps = & $pythonExe -c "import Crypto, UnityPy, UnityPy.export, PIL, numpy, unicorn, capstone; print('deps OK')" 2>&1
if ($LASTEXITCODE -eq 0) {
    Write-Host "  $testDeps" -ForegroundColor Green
} else {
    Write-Warning "Dependency smoke test failed: $testDeps"
}

# The C++ runtime a native wheel loads must be the bundled one: one from the
# build machine's System32 here is one a clean PC does not have (PAD-821).
$testVc = & $pythonExe -c "import ctypes, os, sys, astc_encoder, UnityPy; k = ctypes.WinDLL('kernel32'); k.GetModuleHandleW.restype = ctypes.c_void_p; h = k.GetModuleHandleW('msvcp140.dll'); b = ctypes.create_unicode_buffer(1024); k.GetModuleFileNameW(ctypes.c_void_p(h), b, 1024); p = b.value; print('C++ runtime bundled:', p) if h and os.path.dirname(p).lower() == os.path.dirname(sys.executable).lower() else (_ for _ in ()).throw(SystemExit('msvcp140.dll not loaded from the bundle: %r' % p))" 2>&1
if ($LASTEXITCODE -eq 0) {
    Write-Host "  $testVc" -ForegroundColor Green
} else {
    Write-Error "C++ runtime smoke test failed: $testVc"
    exit 1
}

# imageio-ffmpeg must ship a real ffmpeg binary, not just the package (the app
# relies on it for Replace Audio/Video conversion with no system install).
$testFfmpeg = & $pythonExe -c "import imageio_ffmpeg, os; p = imageio_ffmpeg.get_ffmpeg_exe(); print('ffmpeg bundled:', p) if os.path.isfile(p) else (_ for _ in ()).throw(SystemExit('no ffmpeg binary'))" 2>&1
if ($LASTEXITCODE -eq 0) {
    Write-Host "  $testFfmpeg" -ForegroundColor Green
} else {
    Write-Warning "Bundled ffmpeg smoke test failed: $testFfmpeg"
}

# --- Compile Inno Setup installer -----------------------------------------
Write-Host "`nCompiling installer..." -ForegroundColor Cyan
$issFile = Join-Path $ScriptDir "pinball_decryptor.iss"
& $InnoSetupPath /Qp "/DAppVersion=$AppVersion" "/DPythonDir=$PythonDir" "/DProjectDir=$ProjectDir" $issFile

if ($LASTEXITCODE -eq 0) {
    $outputDir = Join-Path $ScriptDir "Output"
    Write-Host "`n========================================" -ForegroundColor Green
    Write-Host "  Build successful!" -ForegroundColor Green
    Write-Host "  Output: $outputDir" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
} else {
    Write-Error "Inno Setup compilation failed with exit code $LASTEXITCODE"
    exit 1
}
