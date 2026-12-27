"""Static + structural checks for the prerequisite installers.

Several installer bugs reached users because the installer scripts
had no test coverage:

  * GDRE Tools install — a bash script embedded in a PowerShell
    here-string picked up a UTF-8 BOM and CRLF line endings, which
    broke it inside WSL ("set: command not found", unterminated
    heredoc).
  * faster-whisper — the pip step searched only PATH for a Python, so
    on a packaged install (which ships its own Python and puts nothing
    on PATH) it silently skipped the install.
  * GDRE prereq check — the BOF gdre_tools probe used `which`, a PATH
    lookup that traverses WSL's appended Windows PATH and failed
    intermittently, reporting GDRE missing when it was installed.
  * faster-whisper perms — the elevated installer pip-installed it
    under Program Files with permissions the normal-user app process
    could not read ([Errno 13] Permission denied on import). A plain
    `icacls /grant` didn't fully fix it; the install step must
    `icacls /reset` the bundled-Python tree so it re-inherits the
    parent ACL. The Inno installer repeats the repair on every
    install, so an install-over-the-top fixes an already-broken
    machine without re-running the prerequisites installer.
  * macOS / Linux plugin discovery — PyInstaller's static-import
    analyser cannot follow ``importlib.import_module(<string>)`` in
    ``core/registry.py``, so without explicit ``--collect-submodules
    pinball_decryptor.plugins`` the .app / AppImage shipped with an
    empty plugins/ tree and every plugin failed with "No module
    named pinball_decryptor.plugins.<name>" on launch (v0.7.1 macOS
    build hit this).

These tests guard those classes: installer shell scripts must stay
LF-only and parse clean, the PowerShell installer must stay
syntactically valid, and the specific fixes must not regress.

A true end-to-end run of the installer (WSL provisioning, apt, etc.)
isn't feasible in CI — `wsl --install` needs a reboot and nested
virtualisation.  These are the checks that *are* feasible and would
have caught both shipped bugs.
"""

import fnmatch
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import HAS_BASH

REPO = Path(__file__).resolve().parent.parent
INSTALLER = REPO / "installer"
SH_SCRIPTS = sorted(INSTALLER.glob("*.sh"))
PS1 = INSTALLER / "install_prerequisites.ps1"
ISS = INSTALLER / "pinball_decryptor.iss"
PYINSTALLER_BUILD_SCRIPTS = [
    INSTALLER / "build_macos.sh",
    INSTALLER / "build_linux.sh",
]
WINDOWS_BUILD = INSTALLER / "build.ps1"

#: Every pinned requirement file in the repo, and which build each belongs to.
REQ_FILES = {
    "requirements/requirements.txt": "the app's own runtime dependencies",
    "requirements/requirements-build.txt": "what the frozen Mac/Linux builds add",
    "requirements/requirements-windows.txt": "what the Windows bundled Python adds",
    "requirements/requirements-ui.txt": "the app window: pywebview and its web view backends",
}
_REQ_NAME_RE = re.compile(r"requirements(?:-[a-z]+)?\.txt")


def _requirement_names(path):
    """The package names a requirements file declares, lowercased."""
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and not line.startswith("-"):
            names.add(re.split(r"[=<>!~;\[ ]", line)[0].strip().lower())
    return names


def _declared_packages(script):
    """What a build script installs, FOLLOWING the requirement files it names.

    The package lists used to be typed into each build script (and into each
    release job), so a test could look for a name in the script's own text.
    They are files now - one list instead of five - and these tests have to
    follow the same trail pip does, or they end up asserting on a name that
    survives only in a comment.  That is not hypothetical: the sounddevice
    guard below kept passing on a build.ps1 that no longer installed it,
    because the word was still in the paragraph explaining why it matters.
    """
    src = script.read_text(encoding="utf-8", errors="replace")
    names = set()
    for fname in set(_REQ_NAME_RE.findall(src)):
        f = REPO / "requirements" / fname
        if f.is_file():
            names |= _requirement_names(f)
    # Anything still installed by name on a pip line, so a script that goes
    # back to an inline package is measured the same way.
    for line in src.splitlines():
        # A comment that TALKS about `pip install` is not one: build.ps1's own
        # paragraph explaining why the deps go into the bundled Python would
        # otherwise register a package called "into".
        if line.lstrip().startswith("#"):
            continue
        if "pip install" not in line and "pip3 install" not in line:
            continue
        body = re.sub(r"-r\s+\S+", " ", line.split("install", 1)[1])
        body = re.sub(r"\$\w+|@\w+|\"[^\"]*\"|\|.*$", " ", body)
        # The lookbehind is what keeps `--user` from reading as a package
        # called "user": a match may not start inside a longer word or after
        # a dash.
        for tok in re.findall(r"(?<![-\w])[A-Za-z][A-Za-z0-9_.-]{2,}", body):
            names.add(tok.lower())
    return names


def test_installer_layout():
    """The shared GDRE script and the PowerShell installer must exist."""
    assert PS1.is_file(), "install_prerequisites.ps1 missing"
    assert ISS.is_file(), "pinball_decryptor.iss missing"
    assert (INSTALLER / "install_gdre.sh").is_file(), (
        "install_gdre.sh missing — both installers depend on it")
    assert SH_SCRIPTS, "no installer shell scripts found"


@pytest.mark.parametrize("sh", SH_SCRIPTS, ids=lambda p: p.name)
def test_shell_script_is_lf_only(sh):
    """Installer .sh files run under bash (WSL / Linux); a stray CR
    breaks heredoc terminators and `#!` shebang lines.  `.gitattributes`
    pins them to LF — this catches a regression of that."""
    assert b"\r" not in sh.read_bytes(), (
        f"{sh.name} contains CR bytes — must be LF-only "
        f"(see .gitattributes: '*.sh text eol=lf')")



@pytest.mark.skipif(not HAS_BASH,
                    reason="no working bash (WSL launcher without a distro?)")
@pytest.mark.parametrize("sh", SH_SCRIPTS, ids=lambda p: p.name)
def test_shell_script_parses(sh):
    """`bash -n` — syntax-check each installer shell script.

    The script is fed on stdin rather than as a path argument so it
    works whichever `bash` is on PATH — git-bash and the WSL launcher
    disagree on how to interpret a native Windows path."""
    r = subprocess.run(["bash", "-n"], input=sh.read_bytes(),
                       capture_output=True)
    assert r.returncode == 0, (
        f"{sh.name} failed `bash -n`:\n"
        f"{r.stderr.decode('utf-8', 'replace')}")


def _powershell():
    return shutil.which("pwsh") or shutil.which("powershell")


@pytest.mark.skipif(_powershell() is None,
                    reason="PowerShell not available")
def test_powershell_installer_parses():
    """AST-parse install_prerequisites.ps1 — catches syntax breaks
    before they ship (the GDRE bug shipped a script that broke at
    runtime; a parse error in the .ps1 itself would be just as bad)."""
    check = (
        "$e=$null;"
        "[System.Management.Automation.Language.Parser]::ParseFile("
        f"'{PS1}',[ref]$null,[ref]$e)|Out-Null;"
        "if($e){$e|ForEach-Object{Write-Output $_.Message};exit 1}")
    r = subprocess.run([_powershell(), "-NoProfile", "-Command", check],
                       capture_output=True, text=True)
    assert r.returncode == 0, (
        f"install_prerequisites.ps1 has parse errors:\n{r.stdout}")


def test_gdre_install_is_consolidated():
    """Regression guard — GDRE BOM/CRLF bug.

    The GDRE install logic must be the shared install_gdre.sh run as a
    real file, NOT a bash script embedded in a PowerShell here-string
    and piped to WSL (`bash -s`), which is what corrupted it.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "install_gdre.sh" in ps1, (
        "install_prerequisites.ps1 must run the shared install_gdre.sh")
    assert "bash -s" not in ps1, (
        "install_prerequisites.ps1 pipes a script to `bash -s` again — "
        "that reintroduces the BOM/CRLF corruption. Run install_gdre.sh "
        "as a file instead.")


def test_wsl_installs_check_firmware_virtualization():
    """Regression guard — PAD-21 (virtualization disabled in BIOS/UEFI).

    With firmware virtualization off, `wsl --install` fails with
    0x80370102 in plain console color; the message scrolled past a user
    unnoticed through three support round-trips of reinstall advice that
    could never work.  Both WSL install paths (the framework install and
    the Ubuntu registration) must consult Test-VirtualizationDisabled and
    show the red banner instead of attempting a doomed install.  The
    probe must gate on HypervisorPresent — Windows reports the firmware
    flag False whenever a hypervisor is already running, so the flag
    alone would false-positive on every healthy Hyper-V machine.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "HypervisorPresent" in ps1, (
        "Test-VirtualizationDisabled must check HypervisorPresent first — "
        "VirtualizationFirmwareEnabled reads False on machines where a "
        "hypervisor is already running.")
    assert "VirtualizationFirmwareEnabled" in ps1, (
        "install_prerequisites.ps1 must probe the firmware virtualization "
        "flag so a disabled BIOS/UEFI setting is named instead of retried.")
    assert ps1.count("Test-VirtualizationDisabled") >= 3, (
        "Both WSL install paths (WSL2 framework + Ubuntu registration) "
        "must consult Test-VirtualizationDisabled before installing.")


def test_pip_step_uses_bundled_python():
    """Regression guard — faster-whisper skip bug.

    The pip step must look for the app's bundled interpreter
    ({app}\\python\\python.exe), not only a `python` on PATH — a
    packaged install ships its own Python and puts nothing on PATH, so
    a PATH-only search silently skips every pip package.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "python\\python.exe" in ps1, (
        "install_prerequisites.ps1's pip step must discover the bundled "
        "interpreter ({app}\\python\\python.exe) — without it, packaged "
        "installs silently skip pip packages like faster-whisper.")


def test_pip_step_fixes_read_permissions():
    """Regression guard — faster-whisper [Errno 13] (RTS feedback).

    The installer runs elevated; packages it pip-installs under Program
    Files can land unreadable to the normal-user app process. The pip
    step must repair this so `import faster_whisper` (and its deps, e.g.
    typing_extensions) don't fail with Permission denied.

    It must use `icacls /reset` — a plain `/grant` only adds an allow
    ACE and cannot override a stray DENY or broken ACL inheritance
    (this is why the v0.6.3 `/grant`-only fix still left
    typing_extensions.py unreadable). The explicit Users-group
    (SID S-1-5-32-545) grant stays as a belt-and-suspenders guard.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "icacls" in ps1, (
        "install_prerequisites.ps1's pip step must fix file perms on "
        "the bundled Python — without it, elevated-installed pip "
        "packages are unreadable to the app (Errno 13 on import).")
    assert "/reset" in ps1, (
        "install_prerequisites.ps1 must use `icacls /reset` to repair "
        "perms — a plain `/grant` cannot override a DENY ACE or broken "
        "inheritance (v0.6.3's /grant-only fix regressed on this).")
    assert "S-1-5-32-545" in ps1, (
        "install_prerequisites.ps1 should also keep the explicit Users "
        "group (SID S-1-5-32-545) read grant as a belt-and-suspenders "
        "guard for hardened systems with a non-standard Program Files "
        "ACL.")


def test_update_leaves_the_desktop_icon_where_the_user_put_it():
    """PAD-561: Inno deletes and re-creates every shortcut it writes, and
    Explorer drops a re-created desktop icon into the next free slot, so
    each update moved the user's icon.  The desktop entry must sit behind
    DesktopShortcutNeeded, and that check must compare the very values the
    entry writes - otherwise a later edit to one side makes it rewrite the
    icon every time (the bug again) or keep a stale one."""
    iss = ISS.read_text(encoding="utf-8")
    entry = next(line for line in iss.splitlines()
                 if line.startswith('Name: "{autodesktop}\\'))
    assert "Check: DesktopShortcutNeeded" in entry
    func = iss[iss.index("function DesktopShortcutNeeded"):]
    func = func[:func.index("\nend;")]
    name = re.search(r'Name: "([^"]+)"', entry).group(1)
    assert "'%s.lnk'" % name in func
    assert 'Filename: "wscript.exe"' in entry and "'wscript.exe'" in func
    assert 'Parameters: """{app}\\launcher.vbs"""' in entry
    assert "'\"' + ExpandConstant('{app}\\launcher.vbs') + '\"'" in func
    assert 'WorkingDir: "{app}"' in entry
    assert "Link.WorkingDirectory, ExpandConstant('{app}')" in func
    assert 'IconFilename: "{app}\\pinball_decryptor\\icon.ico"' in entry
    assert "ExpandConstant('{app}\\pinball_decryptor\\icon.ico') + ',0'" in func


# Derived from the registry's actual load list, NOT hardcoded — so the
# guard can never go stale.  The moment a manufacturer is added to
# core/registry._PLUGIN_MODULES it becomes required in the build scripts
# too.  A hardcoded copy here is precisely what let American Pinball (ap)
# and Dutch Pinball (dp) be wired into the registry yet omitted from the
# PyInstaller --hidden-import list, so the Linux AppImage / macOS .app
# silently shipped without them (Windows bundles the whole source tree,
# so it was unaffected — which is why the bug only showed on Mint).
from pinball_decryptor.core.registry import _PLUGIN_MODULES as _PLUGIN_PACKAGES


@pytest.mark.parametrize(
    "script", PYINSTALLER_BUILD_SCRIPTS,
    ids=lambda p: p.name)
def test_pyinstaller_explicit_plugin_hidden_imports(script):
    """Regression guard — v0.7.1/v0.7.2/v0.7.3 macOS dead-on-arrival.

    Plugins are loaded dynamically via
    ``importlib.import_module(<string>)`` in core/registry.py.
    PyInstaller's static analyser cannot trace string-based imports,
    AND ``--collect-submodules pinball_decryptor.plugins`` silently
    no-ops at build time in PyInstaller 6.x for packages added via
    ``--paths`` (v0.7.2 and v0.7.3 macOS builds confirmed: empty
    plugins/ tree in the bundle, app crashed at startup with
    "no manufacturer plugins registered").

    The bulletproof mechanism is an explicit ``--hidden-import`` for
    each plugin package: PyInstaller then imports the package's
    __init__.py during analysis and follows the transitive
    manufacturer.py / pipeline.py imports the normal way.

    Every plugin in the registry MUST appear in the build script's
    --hidden-import list, or the bundle will silently drop it.
    """
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    assert "pyinstaller" in src.lower(), (
        f"{script.name} is no longer a PyInstaller build script — "
        f"this test needs an updated check.")
    missing = []
    for pkg in _PLUGIN_PACKAGES:
        # Tolerate either single- or double-quoted forms.
        if (f'--hidden-import "{pkg}"' not in src
                and f"--hidden-import '{pkg}'" not in src
                and f"--hidden-import {pkg}" not in src):
            missing.append(pkg)
    assert not missing, (
        f"{script.name} is missing --hidden-import for: "
        f"{', '.join(missing)}.  Without these, the bundle ships "
        f"with no plugin source code and the app crashes on launch "
        f"with 'no manufacturer plugins registered'.  See the "
        f"v0.7.4 fix notes for context.")


# Stern is the one plugin whose engine is imported LAZILY (inside functions,
# via relative imports) so its heavy deps (unicorn/capstone/numpy) aren't
# required at plugin-discovery time.  PyInstaller's static analyser can't
# follow those lazy imports, so each engine submodule needs its own explicit
# --hidden-import or the Linux/macOS bundle silently drops it — and the app
# would crash only later, the moment a user runs Extract/Write.  Glob-derived
# so adding a spike2 module makes it required in the build scripts too (it
# can't go stale the way the v0.7.x per-plugin list did).
_STERN = REPO / "pinball_decryptor" / "plugins" / "stern"

# Top-level stern modules reachable the *normal* way (the `stern` package
# hidden-import pulls in __init__ -> manufacturer -> pipeline/games/formats, all
# top-level imports), so they don't need their own --hidden-import.  Everything
# else at the top level (engine, ext4, rawdevice, radium, ...) is imported
# function-locally by engine.py / pipeline.py and so must be listed explicitly.
_STERN_PKG_REACHABLE = {"__init__", "manufacturer", "pipeline", "games",
                        "formats"}


def _stern_lazy_modules():
    """Glob-derived (top level + spike2/) so a newly-added lazily-imported
    stern engine module becomes required in the build scripts automatically —
    it can't go stale the way a hardcoded list would."""
    mods = ["pinball_decryptor.plugins.stern.spike2"]
    for p in sorted(_STERN.glob("*.py")):
        if p.stem not in _STERN_PKG_REACHABLE:
            mods.append("pinball_decryptor.plugins.stern." + p.stem)
    for p in sorted((_STERN / "spike2").glob("*.py")):
        if p.stem != "__init__":
            mods.append("pinball_decryptor.plugins.stern.spike2." + p.stem)
    return mods


@pytest.mark.skipif(not (_STERN / "spike2").is_dir(),
                    reason="stern spike2 engine not present")
@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_stern_lazy_engine_hidden_imports(script):
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    missing = [m for m in _stern_lazy_modules()
               if f'--hidden-import "{m}"' not in src
               and f"--hidden-import '{m}'" not in src
               and f"--hidden-import {m}" not in src]
    assert not missing, (
        f"{script.name} is missing --hidden-import for stern's lazily-loaded "
        f"engine module(s): {', '.join(missing)}.  PyInstaller cannot follow "
        f"the lazy imports in stern/engine.py, so the bundle would drop these "
        f"and Extract/Write would crash on Linux/macOS.")
    for dep in ("unicorn", "capstone"):
        assert (f'--collect-all "{dep}"' in src or f"--collect-all '{dep}'" in src
                or f"--collect-all {dep}" in src), (
            f"{script.name} must --collect-all {dep} (it ships a native library "
            f"the Spike 2 engine loads at runtime).")


@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_pyinstaller_build_installs_runtime_deps(script):
    """Regression guard — frozen-build missing-deps bug (Stern DOA on macOS).

    The build scripts --collect-all unicorn/capstone (guarded above) and rely
    on PyInstaller's import analysis to bundle numpy/zstandard/etc.  But
    --collect-all and import analysis can only collect what is INSTALLED in the
    build environment.  The v0.15.0 macOS DMG shipped with all four Stern
    prerequisites missing because the build installed a hardcoded list
    (UnityPy/fsb5/pyogg/Pillow) that omitted the requirements/requirements.txt deps
    (unicorn/capstone/numpy) entirely — and a frozen bundle cannot be
    pip-fixed by the user, so the whole Stern audio feature was dead.

    The build MUST install the runtime deps from requirements/requirements.txt (the single
    source of truth) so the collect step actually has something to collect.
    """
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    assert "requirements/requirements.txt" in src, (
        f"{script.name} must `pip install -r requirements/requirements.txt` so the frozen "
        f"bundle includes the declared runtime deps (unicorn/capstone/numpy/"
        f"zstandard/...).  Installing a hardcoded subset is exactly what shipped "
        f"the v0.15.0 macOS DMG with every Stern prerequisite missing.")


@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_pyinstaller_build_pip_files_exist(script):
    """PAD-1919: every ``-r`` file the build's pip commands name exists.

    b6c38237d moved requirements.txt into requirements/ and left both
    scripts on ``$ROOT_DIR/requirements.txt``; every Mac and Linux release
    from v1.708 on died at its first pip step with no installer, and the
    guard above stayed green because a comment carried the new path.  So
    read the real command lines (comments stripped) and resolve each path.
    """
    lines = [ln.split("#", 1)[0] for ln in
             script.read_text(encoding="utf-8", errors="replace").splitlines()]
    named = []
    for ln in lines:
        if not re.search(r"\bpip3?\s+install\b", ln):
            continue
        for path in re.findall(r"-r\s+[\"']?([^\"'\s]+)", ln):
            named.append(path)
            rel = re.sub(r"^\$\{?ROOT_DIR\}?/", "", path)
            assert rel != path, f"{script.name}: -r {path} is not under $ROOT_DIR"
            assert (REPO / rel).is_file(), (
                f"{script.name} installs from {path}, which is not in the repo: "
                "the build stops there and the release ships no installer.")
    assert any(p.endswith("requirements/requirements.txt") for p in named), (
        f"{script.name} has no pip install -r .../requirements/requirements.txt")


@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_pyinstaller_bundles_whisper_stack(script):
    """faster-whisper (Auto-name call-outs) must be bundled into the frozen
    Mac/Linux apps.

    A frozen bundle can't pip-install faster-whisper after the fact, so if it
    isn't collected at build time the feature is unusable there with no user
    workaround.  Installing the package is necessary but not sufficient: its
    native deps (ctranslate2 / onnxruntime / PyAV) need an explicit
    --collect-all to pull their shared libraries into the bundle — import
    analysis alone misses them.
    """
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    assert "faster-whisper" in _declared_packages(script), (
        f"{script.name} must install + collect faster-whisper so Auto-name "
        f"call-outs works in the frozen app (it can't be added post-install).")
    for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "av"):
        assert (f'--collect-all "{pkg}"' in src
                or f"--collect-all '{pkg}'" in src
                or f"--collect-all {pkg}" in src), (
            f"{script.name} must --collect-all {pkg} — faster-whisper's native "
            f"runtime libraries aren't bundled by PyInstaller import analysis "
            f"alone.")


@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_pyinstaller_bundles_ffmpeg(script):
    """The frozen Mac/Linux apps must bundle an ffmpeg binary (via the
    imageio-ffmpeg wheel) so the Replace Audio/Video tabs work without a
    system ffmpeg.

    The apps are frozen, so the user can't install ffmpeg into them, and a Mac
    .app launched from Finder doesn't even inherit a shell PATH to locate a
    brew install.  core/audio.find_ffmpeg() falls back to imageio_ffmpeg's
    bundled binary -- which only exists in the app if the package is both
    installed in the build env AND collected by PyInstaller.
    """
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    assert "imageio-ffmpeg" in _declared_packages(script), (
        f"{script.name} must install imageio-ffmpeg so the frozen app ships a "
        f"working ffmpeg (Replace Audio/Video need it, and a frozen app can't "
        f"have one added later).")
    assert ('--collect-all "imageio_ffmpeg"' in src
            or "--collect-all 'imageio_ffmpeg'" in src
            or "--collect-all imageio_ffmpeg" in src), (
        f"{script.name} must --collect-all imageio_ffmpeg so its bundled "
        f"ffmpeg binary actually lands in the frozen app.")


@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_pyinstaller_collects_all_of_pillow(script):
    """Pillow is --collect-all: its plugins load by name and its native
    libraries are not reachable by static analysis (the v0.86-v0.88
    AppImages shipped half a Pillow and every picture failed to open, "No
    module named ..." in a frozen bundle the user cannot pip-fix).
    --collect-all takes the submodules, the data and the native libraries
    together.
    """
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    assert ('--collect-all "PIL"' in src or "--collect-all 'PIL'" in src
            or "--collect-all PIL" in src), (
        f"{script.name} must --collect-all PIL.")


@pytest.mark.parametrize("script", PYINSTALLER_BUILD_SCRIPTS, ids=lambda p: p.name)
def test_pyinstaller_leaves_tkinter_out(script):
    """The app is a web page in a native window since the web UI cut-over:
    nothing imports tkinter, and PIL.ImageTk (inside --collect-all PIL) would
    otherwise drag Tcl/Tk into the bundle for nothing."""
    if not script.exists():
        pytest.skip(f"{script.name} not present in this checkout")
    src = script.read_text(encoding="utf-8", errors="replace")
    for mod in ("tkinter", "_tkinter"):
        assert f'--exclude-module "{mod}"' in src, (
            f"{script.name} must --exclude-module {mod}")
    for mod in ("PIL.ImageTk", "PIL._tkinter_finder"):
        assert f'--hidden-import "{mod}"' not in src, (
            f"{script.name} still asks for {mod}")


def test_windows_build_installs_runtime_deps():
    """Regression guard — Windows fresh-install missing Stern deps (a tester).

    The Windows app ships an isolated embeddable Python under {app}\\python;
    its bundled site-packages is the ONLY interpreter the app uses (the ._pth
    sandboxes it from any system Python).  build.ps1 must pre-install the
    runtime deps from requirements/requirements.txt into that bundle -- otherwise a fresh
    install has no unicorn/capstone/numpy and Stern audio fails, and a user's
    manual `pip install` into their system Python can't help (wrong
    interpreter: pip reports "already satisfied" while the app still can't
    import them).
    """
    if not WINDOWS_BUILD.exists():
        pytest.skip("build.ps1 not present in this checkout")
    src = WINDOWS_BUILD.read_text(encoding="utf-8", errors="replace")
    assert "requirements/requirements.txt" in src, (
        "build.ps1 must `pip install -r requirements/requirements.txt` into the bundled "
        "Python so a fresh Windows install ships the runtime deps "
        "(unicorn/capstone/numpy/zstandard).  A hardcoded subset is what left "
        "Stern's deps out and pushed users to a wrong-interpreter manual pip.")


def test_windows_build_bundles_ffmpeg():
    """Regression guard — "ffmpeg not found" on a fresh Windows install
    (a tester).

    The Replace Audio/Video tabs convert non-native formats + resample via
    ffmpeg.  On Windows the app's isolated embeddable Python can't fall back to
    a system ffmpeg the user installs into their own interpreter, and a fresh
    box often has none on PATH at all -- so build.ps1 must pip-install
    imageio-ffmpeg into the bundle (it ships a real ffmpeg.exe).
    core/audio.find_ffmpeg() + ensure_bundled_ffmpeg_on_path() then expose it,
    the same way the Mac/Linux frozen apps already do.
    """
    if not WINDOWS_BUILD.exists():
        pytest.skip("build.ps1 not present in this checkout")
    src = WINDOWS_BUILD.read_text(encoding="utf-8", errors="replace")
    assert "imageio-ffmpeg" in src, (
        "build.ps1 must install imageio-ffmpeg into the bundled Python so a "
        "fresh Windows install ships a working ffmpeg -- otherwise Replace "
        "Audio/Video show 'ffmpeg not found' and can't convert/resample.")


def test_windows_installer_offers_every_stern_pip_dep():
    """Regression guard — Stern absent from Install Missing (a tester).

    install_prerequisites.ps1 (what the GUI's "Install Missing" runs) had no
    Stern Pinball entry, so its manufacturer picker showed no Spike 2 option
    and a Windows user could not install unicorn/capstone through the app at
    all.  Derive Stern's pip-probe prerequisites from the registry and require
    each to appear in the installer, so a newly-added Stern pip dep can't go
    stale here the way the original omission did.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "Stern Pinball" in ps1, (
        "install_prerequisites.ps1 has no 'Stern Pinball' entry -- the GUI's "
        "Install Missing then offers no Spike 2 option, so Windows users can't "
        "install unicorn/capstone through the app.")
    from pinball_decryptor.core.registry import load_plugins, get_manufacturer
    load_plugins()
    stern = get_manufacturer("stern")
    pip_prereqs = [p for p in stern.prerequisites
                   if p.probe.startswith("python:")]
    missing = [p.name for p in pip_prereqs
               if p.name not in ps1 and p.name.replace("-", "_") not in ps1]
    assert not missing, (
        f"install_prerequisites.ps1's Stern entry is missing pip prereq(s): "
        f"{', '.join(missing)} -- Install Missing won't install them on Windows.")


def _bash_has_associative_arrays():
    """macOS ships bash 3.2, which has no ``declare -A`` and no ``${v,,}``.

    The picker below is executed rather than read, so it needs a bash that can
    actually run it.  The script itself only ever runs on the Linux side, where
    bash is 5.x."""
    if not HAS_BASH:
        return False
    r = subprocess.run(["bash", "-c", 'echo "${BASH_VERSINFO[0]}"'],
                       capture_output=True, timeout=30)
    try:
        return int(r.stdout.decode().strip()) >= 4
    except (ValueError, AttributeError):
        return False


HAS_BASH4 = _bash_has_associative_arrays()


def _run_linux_picker(pick, pm=None, through=None):
    """Run install_prerequisites_linux.sh's REAL picker with `pick` typed in.

    The manifest, the menu and the selection logic are lifted verbatim, down to
    the dedup that produces the apt list; only the `read` is replaced, because
    that is the one line a test cannot answer.  Nothing installs: the slice
    ends before the first apt-get.

    Fed to bash ON STDIN for the reason the other shell tests here give — a
    Windows `bash` is git-bash on one host and the WSL launcher on the next,
    and only one of them can read a C:\\... path.
    """
    src = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8")
    body = src[src.index("declare -A MFR_NAMES=("):]
    # The slice ends at the package list unless a later line is asked for
    # (the AUR dedup sits after it).
    end = through or 'all_packages=("${!pkg_set[@]}")'
    body = body[:body.index(end) + len(end)]
    lines = [ln for ln in body.splitlines()
             if not ln.startswith("read -rp")]
    harness = "\n".join(lines) + (
        '\nprintf "selected: %s\\n" "${selected[*]:-}"'
        '\nprintf "packages: %s\\n" "$(printf \'%s\\n\' '
        '"${all_packages[@]}" | sort | tr \'\\n\' \' \')"'
        '\nprintf "aur: %s\\n" "${all_aur_packages[*]:-}"\n')
    # `pm` stands in for the detection at the top of the script, which the
    # slice starts below: PM=pacman is what it sets on Arch, and unset is apt
    # exactly as it is in the script.
    head = "pick=%s\n" % pick + ("PM=%s\n" % pm if pm else "")
    r = subprocess.run(["bash", "-s"],
                       input=(head + harness).encode("utf-8"),
                       capture_output=True, timeout=120)
    return r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


@pytest.mark.skipif(not HAS_BASH4, reason="no bash 4+ to run the picker with")
def test_linux_picker_can_actually_select_every_manufacturer_it_lists():
    """★ PAD-104 — "All of the above" installed nothing for Stern.

    The menu is built from MFR_NAMES, so it has listed `[6] Stern Pinball`
    since v0.110.0.  The two places that decide what a typed answer MEANS were
    a second, hardcoded copy that stayed at five:

        if [ "${pick,,}" = "a" ]; then selected=(1 2 3 4 5)
        ...  case "$t" in 1|2|3|4|5) selected+=("$t") ;; esac

    So "a" installed every other manufacturer's packages and none of Stern's,
    "6" answered "No manufacturers selected - nothing to install", and "2,6"
    installed Spooky's and reported success.  What that costs is
    qemu-user-static and the four packages beside it, and on Linux the app has
    no other way to install them: "Set up emulator..." installs through
    `wsl -u root`, so off Windows it can only print the command.

    Runs the real picker rather than grepping for the fix, because the next
    version of this bug will not be spelled the same way."""
    ids = sorted(int(m) for m in re.findall(
        r"^\s*\[(\d+)\]=",
        (INSTALLER / "install_prerequisites_linux.sh").read_text(
            encoding="utf-8").split("MFR_NAMES=(", 1)[1].split("\n)", 1)[0],
        re.M))
    assert 6 in ids, "the Linux installer lost its Stern manufacturer entry"

    all_out = _run_linux_picker("a")
    for i in ids:
        assert re.search(r"\b%d\b" % i, all_out.split("packages:")[0]), (
            f'"All of the above" does not select manufacturer [{i}] — the '
            f'menu offers it and the picker drops it:\n{all_out}')
    # The one the report was about, by name: a user who picks "all" off a menu
    # that says "and the Emulate tab" must end up with the emulator's packages.
    assert "qemu-user-static" in all_out, all_out

    # ...and each id on its own, because "a" and a typed number are two code
    # paths and only one of them was wrong the first time this shipped.
    for i in ids:
        out = _run_linux_picker(str(i))
        assert "No manufacturers selected" not in out, (
            f'typing "{i}" selects nothing, though the menu offers it:\n{out}')
        assert "packages:" in out and out.split("packages:")[1].strip(), out

    # A pick that is partly valid must not lose the rest of itself in silence.
    mixed = _run_linux_picker("2,%d" % ids[-1])
    assert re.search(r"\b%d\b" % ids[-1], mixed.split("packages:")[0]), mixed
    junk = _run_linux_picker("nope")
    assert "Ignoring" in junk, (
        f"an unrecognised pick is dropped without a word:\n{junk}")


@pytest.mark.skipif(not HAS_BASH4, reason="no bash 4+ to run the installer with")
def test_linux_installer_one_bad_package_does_not_block_the_others():
    """★ PAD-104 / PAD-41 — `apt-get install a b c` is all or nothing.

    A single name apt has no version of fails the WHOLE command and installs
    none of the others; with `set -e` at the top of the script it also kills
    the run before the summary that would have named the culprit.  That is how
    a tester once ended a run four packages short having been told about one
    (PAD-41).  The WSL installer learned it; this one still had the batch.

    The real install and summary blocks are run here against a fake apt where
    exactly one package has no candidate — the same fault the reporter met.
    The fakes are written by the harness into its own mktemp, so nothing
    crosses the git-bash / WSL path boundary; see _run_linux_picker.
    """
    src = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8")
    install = src[src.index("# --- Install ---"):
                  src.index("# --- Custom post-install")]
    summary = src[src.index("# --- Summary ---"):]
    # The one line a test cannot answer, answered — the same substitution
    # _run_linux_picker makes, and for the same reason: the script arrives on
    # stdin, so a `read` left in it would eat its own next line.
    install = re.sub(r'(?m)^\s*read -rp "Try that now.*$', 'try=y', install)
    assert "try=y" in install, "the repair prompt moved; this test cannot answer it"
    harness = r"""
set -euo pipefail
T=$(mktemp -d) || exit 1
cat > "$T/apt-get" <<'APT'
#!/bin/sh
case "$1" in update) exit 0 ;; indextargets) exit 0 ;; esac
for a in "$@"; do
  [ "$a" = "qemu-user-static" ] || continue
  echo "E: Package 'qemu-user-static' has no installation candidate" >&2
  exit 100
done
for a in "$@"; do
  case "$a" in -*|install) continue ;; esac
  echo "$a" >> "$PAD_INSTALLED"
done
APT
cat > "$T/dpkg" <<'DPKG'
#!/bin/sh
[ "$1" = "-s" ] || exit 1
grep -qx "$2" "$PAD_INSTALLED" 2>/dev/null
DPKG
chmod +x "$T/apt-get" "$T/dpkg"
export PAD_INSTALLED="$T/installed"
: > "$PAD_INSTALLED"
export PATH="$T:$PATH"
# A rig laid out the way a source checkout has it, next to installer/.
mkdir -p "$T/installer" "$T/tools/spike2_emu"
cat > "$T/tools/spike2_emu/setupfix.sh" <<'FIX'
#!/bin/sh
echo "RIGCALL $*" >> "$PAD_INSTALLED.rig"
FIX
SCRIPT_DIR="$T/installer"
SUDO=""
all_packages=(qemu-user-static gcc-arm-linux-gnueabihf e2fsprogs ffmpeg)
all_pip_packages=()
"""
    tail = '\necho "--- rig ---"; cat "$PAD_INSTALLED.rig" 2>/dev/null\n'
    r = subprocess.run(
        ["bash", "-s"],
        input=(harness + install + summary + tail).encode("utf-8"),
        capture_output=True, timeout=180)
    said = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    assert r.returncode == 0, (
        "the installer died on a package apt could not get, so the summary "
        "naming it never printed:\n" + r.stderr.decode("utf-8", "replace"))
    # Everything apt CAN get is installed...
    for pkg in ("gcc-arm-linux-gnueabihf", "e2fsprogs", "ffmpeg"):
        assert re.search(r"^\s+%s\s+OK$" % re.escape(pkg), said, re.M), (
            f"{pkg} was taken down by the one package beside it that apt "
            f"has no version of:\n{said}")
    # ...and the one it cannot is named rather than swallowed.
    assert re.search(r"^\s+qemu-user-static\s+MISSING$", said, re.M), said
    # ...and handed to the repair the app already owns, with ONLY the package
    # that failed - a Spooky user must not get an ARM emulator installed as a
    # side effect of being helped.
    rig = said.split("--- rig ---", 1)[-1]
    assert "RIGCALL --packages qemu-user-static" in rig, (
        "apt gave up and nothing else was tried; setupfix.sh --packages is "
        f"where the universe repair and the cross-release fetch live:\n{said}")
    for pkg in ("gcc-arm-linux-gnueabihf", "e2fsprogs", "ffmpeg"):
        assert pkg not in rig, (
            f"{pkg} installed fine and was still handed to the repair:\n{rig}")


# The Debian spellings that have a different Arch name.  One of these reaching
# pacman is "target not found", which fails the whole batch.
_APT_ONLY_SPELLINGS = ("python3-zstandard", "xvfb", "webp", "xorriso",
                       "libc6-dev", "xxd", "python3-tk", "python3-gi",
                       "gir1.2-webkit2-4.1", "busybox-static",
                       "gcc-arm-linux-gnueabihf")


def _linux_manifest_ids(src, name):
    return sorted(int(m) for m in re.findall(
        r"^\s*\[(\d+)\]=",
        src.split(name + "=(", 1)[1].split("\n)", 1)[0], re.M))


@pytest.mark.skipif(not HAS_BASH4, reason="no bash 4+ to run the picker with")
def test_linux_installer_speaks_pacman_for_every_manufacturer_it_lists():
    """★ Arch.  A user on Omarchy (an Arch spin) reported on 2026-09-06 that
    the app ran from source without a fault - having translated the apt names
    by hand, because this installer stopped at its first line for any distro
    without apt-get ("This installer expects an apt-based distro"), and the
    app's Install Missing button IS this script.  Now it speaks pacman, from a
    second manifest in Arch's spelling.

    Runs the real picker with PM=pacman - the variable the detection at the
    top sets on Arch - for every manufacturer the menu lists, and checks that
    what comes out is Arch's spelling and nothing else: a manufacturer with an
    apt list and no pacman list would install nothing and say so only in the
    summary, and one Debian name leaking through is pacman's "target not
    found", which fails the whole batch."""
    src = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8")
    ids = _linux_manifest_ids(src, "MFR_NAMES")
    # Static parity first: the two manifests list the same manufacturers.
    assert (_linux_manifest_ids(src, "MFR_PACMAN_PACKAGES")
            == _linux_manifest_ids(src, "MFR_PACKAGES") == ids), (
        "the apt and pacman manifests list different manufacturers")

    for i in ids:
        out = _run_linux_picker(str(i), pm="pacman")
        pkgs = out.split("packages:")[1].split("\n")[0].split()
        assert pkgs, f"[{i}] installs nothing on Arch:\n{out}"
        leaked = [p for p in pkgs if p in _APT_ONLY_SPELLINGS]
        assert not leaked, (
            f"[{i}] hands pacman a Debian name: {leaked} - that is "
            f"'target not found', and the whole batch with it:\n{out}")

    # The one the Windows report (PAD-104) was about, now on Arch: everything
    # the Emulate tab needs, in Arch's spelling, including the binfmt
    # registration Arch splits into its own package.
    stern = _run_linux_picker("6", pm="pacman")
    stern_pkgs = stern.split("packages:")[1].split("\n")[0].split()
    for p in ("qemu-user-static", "qemu-user-static-binfmt", "gcc",
              "e2fsprogs", "fuse3", "python-gobject", "webkit2gtk-4.1",
              "ffmpeg", "busybox"):
        assert p in stern_pkgs, f"Stern's pacman list lacks {p}:\n{stern}"

    # ...and the apt path is untouched by the second manifest: PM unset is
    # apt, and none of Arch's spellings reach it.
    apt = _run_linux_picker("a")
    apt_pkgs = set(apt.split("packages:")[1].split("\n")[0].split())
    arch_only = {"qemu-user-static-binfmt", "tinyxxd", "python-zstandard",
                 "busybox", "tk", "python-gobject", "webkit2gtk-4.1",
                 "libisoburn", "libwebp", "xorg-server-xvfb"}
    assert not (apt_pkgs & arch_only), (
        f"Arch names reached the apt list: {apt_pkgs & arch_only}\n{apt}")


@pytest.mark.skipif(not HAS_BASH4, reason="no bash 4+ to run the picker with")
def test_linux_installer_names_the_aur_cross_compiler_instead_of_failing_on_it():
    """Arch's repositories have no ARM cross compiler; the AUR does
    (arm-linux-gnueabihf-gcc), and the AUR is recipes, not packages - nothing
    an install script running as root should build.  Putting the name in the
    pacman list would be "target not found" for the whole Stern batch; leaving
    it out would be a rig that cannot build its shim and no word why.  So it
    is a third list, NAMED after the install, and only when Stern was picked
    on Arch."""
    end = 'all_aur_packages=("${!aur_set[@]}")'
    stern = _run_linux_picker("6", pm="pacman", through=end)
    assert "arm-linux-gnueabihf-gcc" in stern.split("aur:")[1], stern
    assert "arm-linux-gnueabihf-gcc" not in stern.split(
        "packages:")[1].split("\n")[0], (
        "the AUR package is in the pacman batch, where it can only fail:\n"
        + stern)
    spooky = _run_linux_picker("2", pm="pacman", through=end)
    assert not spooky.split("aur:")[1].strip(), (
        "a Spooky user is told to build an ARM toolchain:\n" + spooky)
    apt = _run_linux_picker("6", through=end)
    assert not apt.split("aur:")[1].strip(), (
        "apt users are sent to the AUR:\n" + apt)


@pytest.mark.skipif(not HAS_BASH4, reason="no bash 4+ to run the installer with")
def test_linux_installer_pacman_one_bad_package_does_not_block_the_others():
    """The pacman path of the install block, against a fake pacman that has no
    `tk`.  pacman's "target not found" fails the whole transaction exactly as
    apt's "no installation candidate" does (PAD-104 / PAD-41), so the same
    batch-then-one-at-a-time, and the same summary naming the one it could
    not get.  Checked besides:

      * the batch is `-Syu` and the retries `-Su` - a `-S` after a refresh
        with no `-u` is the partial upgrade Arch does not support;
      * apt's repair (setupfix.sh) is not reached, and neither apt-get nor
        dpkg is called: their answers mean nothing here;
      * a package whose only command is already on the PATH (vim's xxd for
        tinyxxd, which would CONFLICT with it, not no-op) is skipped and still
        reads OK;
      * the AUR cross compiler is named with the way to get it, never handed
        to pacman, and reads MISSING (AUR) rather than vanishing.
    """
    src = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8")
    install = src[src.index("# --- Install ---"):
                  src.index("# --- Custom post-install")]
    summary = src[src.index("# --- Summary ---"):]
    # apt's repair prompt is in the slice; on Arch it must never be reached,
    # so it is left in as the `read` it is - reaching it would hang, and the
    # timeout below is what fails the test then.
    assert 'read -rp "Try that now' in install
    harness = r"""
set -euo pipefail
T=$(mktemp -d) || exit 1
cat > "$T/pacman" <<'PM'
#!/bin/sh
echo "PACMAN $*" >> "$PAD_INSTALLED.calls"
if [ "$1" = "-Qq" ]; then grep -qx "$2" "$PAD_INSTALLED" 2>/dev/null; exit $?; fi
for a in "$@"; do
  [ "$a" = "tk" ] || continue
  echo "error: target not found: tk" >&2
  exit 1
done
for a in "$@"; do
  case "$a" in -*) continue ;; esac
  echo "$a" >> "$PAD_INSTALLED"
done
PM
cat > "$T/apt-get" <<'APT'
#!/bin/sh
echo "APT $*" >> "$PAD_INSTALLED.calls"; exit 99
APT
cat > "$T/dpkg" <<'DPKG'
#!/bin/sh
echo "DPKG $*" >> "$PAD_INSTALLED.calls"; exit 1
DPKG
printf '#!/bin/sh\nexit 0\n' > "$T/xxd"
chmod +x "$T/pacman" "$T/apt-get" "$T/dpkg" "$T/xxd"
export PAD_INSTALLED="$T/installed"
: > "$PAD_INSTALLED"; : > "$PAD_INSTALLED.calls"
export PATH="$T:$PATH"
mkdir -p "$T/installer" "$T/tools/spike2_emu"
cat > "$T/tools/spike2_emu/setupfix.sh" <<'FIX'
#!/bin/sh
echo "RIGCALL $*" >> "$PAD_INSTALLED.calls"
FIX
SCRIPT_DIR="$T/installer"
SUDO=""
PM=pacman
declare -A PM_CMD_OF=([tinyxxd]="xxd")
all_packages=(qemu-user-static qemu-user-static-binfmt tk e2fsprogs tinyxxd)
all_aur_packages=(arm-linux-gnueabihf-gcc)
all_pip_packages=()
"""
    tail = '\necho "--- calls ---"; cat "$PAD_INSTALLED.calls"\n'
    r = subprocess.run(
        ["bash", "-s"],
        input=(harness + install + summary + tail).encode("utf-8"),
        capture_output=True, timeout=180)
    said = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    assert r.returncode == 0, (
        "the installer died on a package pacman could not get, so the "
        "summary naming it never printed:\n"
        + r.stderr.decode("utf-8", "replace") + said)
    for pkg in ("qemu-user-static", "qemu-user-static-binfmt", "e2fsprogs"):
        assert re.search(r"^\s+%s\s+OK$" % re.escape(pkg), said, re.M), (
            f"{pkg} was taken down by the one package beside it that pacman "
            f"has no target for:\n{said}")
    assert re.search(r"^\s+tk\s+MISSING$", said, re.M), said
    assert "pacman could not install: tk" in said, said
    assert "sudo pacman -S --needed tk" in said, said
    # tinyxxd: skipped for the xxd already on the PATH, and still OK.
    assert "tinyxxd: already have xxd - skipping" in said, said
    assert re.search(r"^\s+tinyxxd\s+OK$", said, re.M), said
    # The AUR one: named with the way to get it, and not swallowed.
    assert "yay -S arm-linux-gnueabihf-gcc" in said, said
    assert re.search(r"^\s+arm-linux-gnueabihf-gcc\s+MISSING \(AUR", said,
                     re.M), said

    calls = said.split("--- calls ---", 1)[1]
    installs = [ln for ln in calls.splitlines()
                if ln.startswith("PACMAN ") and " -Q" not in ln]
    assert installs and installs[0].startswith(
        "PACMAN -Syu --needed --noconfirm "), installs
    assert "tinyxxd" not in installs[0], (
        "a package another one already provides was handed to pacman, "
        "which refuses the conflict and the batch with it: " + installs[0])
    assert "arm-linux-gnueabihf-gcc" not in " ".join(installs), installs
    for ln in installs[1:]:
        assert ln.startswith("PACMAN -Su --needed --noconfirm "), (
            "a retry with no -u after a refresh is the partial upgrade Arch "
            "does not support: " + ln)
    assert "APT " not in calls and "DPKG " not in calls, (
        "the pacman path reached for apt:\n" + calls)
    assert "RIGCALL" not in calls, (
        "apt's repair (setupfix.sh) was run on Arch, where none of its "
        "repairs mean anything:\n" + calls)


@pytest.mark.skipif(not HAS_BASH4, reason="no bash 4+ to run the installer with")
def test_linux_installer_without_apt_or_pacman_prints_both_spellings():
    """The hand list for a distro this script does not speak.  It used to be
    the apt names alone; now every name that differs carries Arch's beside
    it, so the next distro's user has two spellings to go on rather than one,
    and the script still stops with a non-zero exit rather than pretending."""
    src = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8")
    block = src[src.index("# --- Which package manager"):
                src.index("# --- Manufacturer manifest")]
    r = subprocess.run(
        ["bash", "-s"],
        input=("set -euo pipefail\nPATH=/nonexistent\n" + block).encode("utf-8"),
        capture_output=True, timeout=60)
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 1, (r.returncode, out, r.stderr)
    for apt_name, arch_name in (("python3-gi", "python-gobject"),
                                ("gir1.2-webkit2-4.1", "webkit2gtk-4.1"),
                                ("gcc-arm-linux-gnueabihf",
                                 "arm-linux-gnueabihf-gcc"),
                                ("xxd", "tinyxxd"),
                                ("busybox-static", "busybox"),
                                ("python3-zstandard", "python-zstandard")):
        assert apt_name in out and arch_name in out, (apt_name, arch_name, out)
    assert "pacman" in out and "apt" in out, out

@pytest.mark.skipif(_powershell() is None, reason="PowerShell not available")
def test_windows_installer_hands_a_failed_package_to_the_rigs_repair(tmp_path):
    r"""★ PAD-104, the reporter's own platform.

    "I installed everything but the qemu-user-static is missing" is the whole
    of what this installer told a Windows user, because a WSL package that apt
    would not install got `Write-FAIL` and nothing else — one red word in a
    summary, no reason, and no route.

    The route existed the entire time, in tools\spike2_emu\setupfix.sh: the
    index refresh, the `universe` repair (Ubuntu keeps qemu-user-static AND
    ffmpeg there, so a distro with that component off loses exactly the two
    packages the Emulate tab cannot start without), one package at a time, and
    the cross-release fetch of the one .deb that depends on nothing.  This is
    the test that the installer reaches it.

    Runs the real functions against a fake wsl.exe rather than checking the
    file for the right words, because the next version of this bug will not be
    spelled the same way.  The fake is laid out like a source checkout so
    Get-RigSetupFix's own path logic is under test too.
    """
    ps1 = PS1.read_text(encoding="utf-8")
    block = ps1[ps1.index("function Get-RigSetupFix"):
                ps1.index("# 3. WSL-side packages (apt)")]

    (tmp_path / "installer").mkdir()
    (tmp_path / "tools" / "spike2_emu").mkdir(parents=True)
    (tmp_path / "tools" / "spike2_emu" / "setupfix.sh").write_text("#!/bin/bash\n")
    (tmp_path / "installer" / "block.ps1").write_text(block, encoding="utf-8")

    fake = tmp_path / "fakewsl"
    fake.mkdir()
    (fake / "fakewsl.py").write_text(
        "import sys, os\n"
        "a = sys.argv[1:]\n"
        "while a and a[0] in ('-u', 'root', '--', '-e'):\n"
        "    a.pop(0)\n"
        "if a and a[0] == 'wslpath':\n"
        "    print('/mnt/c/rig/setupfix.sh')\n"
        "elif a and a[0] == 'bash':\n"
        "    d = os.path.dirname(os.path.abspath(__file__))\n"
        "    open(os.path.join(d, 'argv.txt'), 'w').write(' '.join(a))\n"
        "    print('result=ok')\n", encoding="utf-8")
    (fake / "wsl.cmd").write_text(
        '@echo off\r\n"%s" "%%~dp0fakewsl.py" %%*\r\n' % sys.executable,
        encoding="ascii")
    # ...and a Unix-executable stub of the same fake, so this test runs under
    # pwsh on the macOS / Linux CI runners too.  A .cmd is not an executable
    # off Windows, so the Windows-only stub left `wsl` unresolved there and
    # failed the whole run (a real red on those two runners).
    wsl_sh = fake / "wsl"
    wsl_sh.write_text(
        '#!/bin/sh\nexec "%s" "%s" "$@"\n'
        % (sys.executable, (fake / "fakewsl.py").as_posix()),
        encoding="ascii")
    try:
        wsl_sh.chmod(0o755)
    except OSError:
        pass

    harness = r"""
$ErrorActionPreference = "Stop"
$env:PATH = "{fake}" + [IO.Path]::PathSeparator + $env:PATH
$script:results = @()
function Write-Step($msg) {{ Write-Host "=== $msg ===" }}
# qemu comes back after the repair; the compiler does not.
function Test-WslPkg($p)  {{ return ($p.label -eq "qemu-user-static") }}
. "{block}"
$failed = @(
    @{{ label="qemu-user-static"; pkg="qemu-user-static"; probe="qemu-arm-static" }},
    @{{ label="gcc + libc6-dev";  pkg="gcc libc6-dev";    probe="gcc" }}
)
foreach ($p in $failed) {{
    $script:results += [PSCustomObject]@{{Name=$p.label; Status="Missing"}}
}}
Repair-WslPackages $failed
Write-Host "--- results ---"
$script:results | ForEach-Object {{ "{{0}}={{1}}" -f $_.Name, $_.Status }}
""".format(fake=str(fake).replace("\\", "\\\\"),
           block=str(tmp_path / "installer" / "block.ps1").replace("\\", "\\\\"))
    harness_file = tmp_path / "harness.ps1"
    harness_file.write_text(harness, encoding="utf-8")

    r = subprocess.run(
        [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(harness_file)],
        input=b"\n", capture_output=True, timeout=180)
    said = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")

    # It reached the rig, with the apt NAMES (not the labels: "gcc +
    # libc6-dev" is one line here and two packages to apt)...
    argv = (fake / "argv.txt")
    assert argv.is_file(), (
        "a WSL package apt would not install is still a dead end — "
        f"setupfix.sh was never run:\n{said}\n{r.stderr.decode('utf-8', 'replace')}")
    handed = argv.read_text()
    assert "--packages" in handed, handed
    for name in ("qemu-user-static", "gcc", "libc6-dev"):
        assert name in handed, handed

    # ...and the summary is re-probed afterwards rather than left at the word
    # the first attempt wrote, which is the whole point of running it.
    assert "qemu-user-static=Installed" in said, said
    assert "gcc + libc6-dev=Missing" in said, said


def test_setupfix_packages_mode_stops_before_it_changes_the_machine():
    """`--packages` is step ONE of setupfix.sh and must stay that way.

    Both prerequisite installers now call it when apt will not install
    something (PAD-104).  Steps 2-4 of that script register the kernel's ARM
    handler, append `[boot] systemd=true` to /etc/wsl.conf and build criu from
    source over several minutes — all of them the Emulate tab's own button,
    behind its own consent dialog.  A prerequisites run that quietly did them
    would be doing more than its name says, so the early exit has to sit above
    step 2 and the caller has to be able to name its own packages."""
    fix = (REPO / "tools" / "spike2_emu" / "setupfix.sh").read_text(
        encoding="utf-8")
    assert "--packages" in fix, "setupfix.sh lost the mode both installers call"
    stop = fix.rindex('if [ "$packages_only" = 1 ]; then')
    assert stop < fix.index("# ---- 2."), (
        "setupfix.sh --packages now runs past the packages: a prerequisites "
        "run would register a binfmt handler / write /etc/wsl.conf / build "
        "criu without ever saying so.")
    # An explicit list, so helping a JJP user does not install an emulator.
    assert re.search(r'packages_only.*=.*1.*\n.*"\$#".*-gt.*0', fix) or \
        re.search(r'\[ "\$#" -gt 0 \]', fix), (
        "setupfix.sh --packages no longer accepts the caller's own package "
        "list, so an installer can only ask for the emulator's four")


def test_both_installers_ship_beside_the_repair_they_call():
    """The repair has to BE there, on both platforms, or it is not a repair.

    Windows: pinball_decryptor.iss puts the rig at {app}\\tools\\spike2_emu and
    install_prerequisites.ps1 at {app}\\, which is the relative path
    Get-RigSetupFix walks.

    Linux: the AppImage never carried install_prerequisites_linux.sh at all,
    so the gear menu's "Install Prerequisites" answered "Could not locate
    install_prerequisites_linux.sh" and the ONE automated way to install the
    emulator's packages on Linux was reachable only from a git checkout
    (PAD-104).  It ships in `installer/`, which is both where app.py looks and
    where ../tools/spike2_emu lands it on top of the rig."""
    iss = ISS.read_text(encoding="utf-8", errors="replace")
    assert re.search(r'DestDir:\s*"\{app\}\\tools\\spike2_emu"', iss), (
        "the Windows installer no longer ships the rig beside "
        "install_prerequisites.ps1, so its apt repair cannot be found")

    linux_build = (INSTALLER / "build_linux.sh").read_text(encoding="utf-8")
    assert "install_prerequisites_linux.sh:installer" in linux_build, (
        "the AppImage does not carry the prerequisite installer, so Install "
        "Prerequisites cannot run on a packaged Linux install")
    assert "install_gdre.sh:installer" in linux_build, (
        "install_prerequisites_linux.sh runs install_gdre.sh by path; without "
        "it the BOF step dies in a packaged install")
    assert "tools/spike2_emu:tools/spike2_emu" in linux_build, (
        "the AppImage no longer carries the rig the installer's repair calls")

    app = (REPO / "pinball_decryptor" / "app.py").read_text(encoding="utf-8")
    search = app.split("def _find_prereqs_script_linux",
                       1)[1].split("\n    def ", 1)[0]
    assert '"installer", "install_prerequisites_linux.sh"' in search, (
        "app.py no longer looks in installer/, which is where the AppImage "
        "puts it")


def _iss_excluded(rel, patterns):
    """Inno Setup's ``Excludes:`` match for ``rel`` (backslash-separated).

    A pattern starting with a backslash matches the START of the path, any
    other pattern its END, component by component; Inno tests directories as
    well as files, so a matched directory takes everything under it."""
    parts = rel.split("\\")
    for pat in patterns:
        pp = pat.lstrip("\\").split("\\")
        if len(pp) > len(parts):
            continue
        cand = parts[:len(pp)] if pat.startswith("\\") else parts[-len(pp):]
        if all(fnmatch.fnmatchcase(c.lower(), p.lower())
               for c, p in zip(cand, pp)):
            return True
    return False


def _iss_tools_entries():
    """``{rig: (flags, excludes)}`` for every ``{#ProjectDir}\\tools\\<rig>``
    Source line, with Inno's backslash continuations joined."""
    text = ISS.read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"\\\r?\n", " ", text)
    out = {}
    for line in text.splitlines():
        m = re.match(r'\s*Source:\s*"\{#ProjectDir\}\\tools\\([^\\"]+)\\\*"'
                     r'\s*;\s*DestDir:\s*"\{app\}\\tools\\([^"]+)"', line)
        if not m or m.group(1) != m.group(2):
            continue
        flags = re.search(r"Flags:\s*([^;]*)", line)
        excl = re.search(r'Excludes:\s*"([^"]*)"', line)
        out[m.group(1)] = (
            flags.group(1).split() if flags else [],
            [p.strip() for p in (excl.group(1) if excl else "").split(",")
             if p.strip()])
    return out


def _rigs_the_app_names():
    """Every ``tools/<rig>`` the app's own code resolves, spelled any way."""
    pat = re.compile(r"""["']tools["']\s*[/,]\s*["']([a-z0-9_]+)["']"""
                     r"""|["']tools/([a-z0-9_]+)""")
    rigs = set()
    for path in (REPO / "pinball_decryptor").rglob("*.py"):
        for m in pat.finditer(path.read_text(encoding="utf-8",
                                             errors="replace")):
            # only a folder the checkout has: the MCP server's JSON-RPC
            # methods "tools/list" and "tools/call" (PAD-844) are no rig
            if (REPO / "tools" / (m.group(1) or m.group(2))).is_dir():
                rigs.add(m.group(1) or m.group(2))
    # ...and every rig THOSE rigs' scripts reach beside themselves: the
    # Spooky P-ROC rig and AP's apiav rig cd to ../../proc_emu, which no
    # tab names, so it never shipped and both failed with exit 7 on every
    # installed copy (PAD-405).
    sib = re.compile(r"""\.\./([a-z0-9_]+_emu)\b"""
                     r"""|["']\.\.["']\s*,\s*["']([a-z0-9_]+_emu)["']""")
    todo = sorted(rigs)
    while todo:
        base = REPO / "tools" / todo.pop()
        if not base.is_dir():
            continue
        for path in list(base.rglob("*.sh")) + list(base.rglob("*.py")):
            for m in sib.finditer(path.read_text(encoding="utf-8",
                                                 errors="replace")):
                rig = m.group(1) or m.group(2)
                if rig not in rigs and (REPO / "tools" / rig).is_dir():
                    rigs.add(rig)
                    todo.append(rig)
    return rigs


def test_the_iss_exclude_matcher_reads_patterns_the_way_inno_does():
    """The check below is only as good as this, so both directions."""
    assert _iss_excluded("__pycache__\\x.pyc", ["__pycache__\\*"])
    assert _iss_excluded("codeselect\\__pycache__\\x.pyc", ["__pycache__\\*"])
    assert _iss_excluded("a\\b\\shot.png", ["*.png"])
    assert _iss_excluded("games", ["games\\*"]) is False
    assert _iss_excluded("games\\godzilla", ["games\\*"])
    assert not _iss_excluded("sub\\games", ["\\games"])
    assert _iss_excluded("games", ["\\games"])
    assert not _iss_excluded("status.sh", ["*.pyc", "*.log", "rootfs\\*"])


def test_the_windows_installer_ships_every_rig_the_app_looks_for():
    """A rig the app resolves beside its package must be in the installer.

    tools\\jjp_emu never had a [Files] line, so on every installed copy the
    Emulate JJP tab said "The JJP emulator rig is missing from tools/jjp_emu -
    this checkout looks incomplete" and greyed out Start; the JJP Multi-boot
    tab and installing an ISO onto a game SSD run mkjjpmulti.py from the same
    folder and could not work either (PAD-162, a Pinside user: "In \\tools
    there are only spike1 and spike2 emu. No jjp.").  A checkout always has
    every rig, so nothing short of installing the app shows this - hence a
    check on the manifest, driven by what the CODE names rather than a list
    here that the next rig would also be missing from.

    Every script ships, too: an Excludes pattern that caught a .sh or .py
    would leave the same "missing" tab behind a line that looks right.
    """
    rigs = _rigs_the_app_names()
    assert {"spike2_emu", "jjp_emu", "spike1_emu"} <= rigs, (
        "the scan no longer finds the rigs the app resolves: %s" % sorted(rigs))
    entries = _iss_tools_entries()
    missing = sorted(r for r in rigs if r not in entries)
    assert not missing, (
        "pinball_decryptor.iss does not ship %s, so an installed app reports "
        "the rig missing" % ", ".join("tools\\" + r for r in missing))

    dropped = []
    for rig in sorted(rigs):
        flags, excludes = entries[rig]
        assert "recursesubdirs" in flags, (
            "tools\\%s ships without recursesubdirs" % rig)
        base = str(REPO / "tools" / rig)
        for dirpath, dirnames, filenames in os.walk(base):
            here = os.path.relpath(dirpath, base).replace(os.sep, "\\")
            here = "" if here == "." else here + "\\"
            # a directory left out takes its contents with it, as in Inno
            dirnames[:] = [d for d in dirnames
                           if not _iss_excluded(here + d, excludes)]
            dropped += ["tools\\%s\\%s%s" % (rig, here, f) for f in filenames
                        if f.endswith((".sh", ".py"))
                        and _iss_excluded(here + f, excludes)]
    assert not dropped, ("the installer's Excludes drop scripts the rig "
                         "runs:\n  " + "\n  ".join(dropped))


def test_the_appimage_ships_the_rigs_its_multiboot_tab_runs():
    """On a Linux desktop the Multi-boot tab runs its tool with python3 from
    beside the package, for Stern and JJP alike (multiboot_backend.py), and a
    JJP ISO onto a game SSD runs mkjjpmulti.py the same way."""
    linux_build = (INSTALLER / "build_linux.sh").read_text(encoding="utf-8")
    for rig in ("spike2_emu", "jjp_emu", "bof_emu"):
        assert "tools/%s:tools/%s" % (rig, rig) in linux_build, (
            "the AppImage does not carry tools/%s" % rig)


def test_the_mac_app_ships_the_rigs_its_multiboot_tab_runs():
    """The macOS twin of the AppImage check above, and it was missing.

    PAD-162 added the rig to the Windows installer and to build_linux.sh and
    left build_macos.sh alone, so no macOS build has ever carried
    tools/jjp_emu.  A Sonic owner's log is full of

      python3: can't open file '/Applications/Pinball Asset Decryptor.app/
      Contents/Resources/tools/jjp_emu/mkjjpmulti.py': No such file
      [multi-boot] plan: exit 2

    on every plan and build he tried (PAD-192).  A checkout always has the
    rig, so only the packaging list can show this.
    """
    mac_build = (INSTALLER / "build_macos.sh").read_text(encoding="utf-8")
    for rig in ("spike2_emu", "jjp_emu", "bof_emu"):
        assert "tools/%s:tools/%s" % (rig, rig) in mac_build, (
            "the macOS .app does not carry tools/%s" % rig)


def test_the_mac_and_linux_apps_carry_the_whole_package_as_files():
    """PyInstaller packs the package's code inside the program, where a rig's
    own python3, a container and a script loaded by path cannot read it.  Each
    such file used to be listed by hand, and a forgotten one was a dead tab
    (PAD-342, PAD-2259): now a clean copy of the whole package goes in."""
    for build in ("build_linux.sh", "build_macos.sh"):
        text = (INSTALLER / build).read_text(encoding="utf-8")
        whole = '--add-data "$STAGE_DIR/pinball_decryptor:pinball_decryptor"'
        assert text.count(whole) == 1, build
        # the copy is made before PyInstaller runs, without compiled leftovers
        staged = text[:text.index(whole)]
        assert "--exclude '__pycache__'" in staged, build
        # nobody goes back to listing single files
        assert '--add-data "$ROOT_DIR/pinball_decryptor/' not in text, build


def test_the_mac_and_linux_builds_stop_when_a_tab_does_not_load():
    """PAD-2259: both run the finished app's own check, after PyInstaller and
    before anything is packed for download."""
    for build, pack in (("build_linux.sh", "# --- Assemble AppDir"),
                        ("build_macos.sh", "# --- Package as DMG")):
        text = (INSTALLER / build).read_text(encoding="utf-8")
        assert "set -euo pipefail" in text, build
        line = re.search(r'^"[^"]+" --check-bundle$', text, re.M)
        assert line, "%s does not check the app it built" % build
        assert text.index("--add-data") < line.start() < text.index(pack), build
    entry = (INSTALLER / "pyinstaller_entry.py").read_text(encoding="utf-8")
    assert '["--check-bundle"]' in entry


def test_the_chicago_gaming_rigs_ship_with_their_built_shims():
    """PAD-2382: only cgc_emu's modes folder shipped, so the installed app had
    no rig to start.  The shims are built files, committed ready to run."""
    text = ISS.read_text(encoding="utf-8", errors="replace")
    for rig, shim in (("cgc_emu", "cgcshim.so"), ("cgcpf_emu", "pfshim.so")):
        m = re.search(r'\\tools\\%s\\\*"; DestDir.*?Excludes: "([^"]*)"' % rig, text, re.S)
        assert m and ".so" not in m.group(1) and "*.*" not in m.group(1), rig
        assert (INSTALLER.parent / "tools" / rig / shim).is_file()


def test_every_tools_folder_of_the_windows_install_ships_in_the_other_two():
    """PAD-2259: the Modes tabs of Spooky, Pinball Brothers, American Pinball,
    Dutch Pinball and others load their maker's builder from tools/, and seven of those
    folders shipped on Windows only."""
    folders = set(re.findall(r'^\s*Source:\s*"\{#ProjectDir\}\\tools\\([^"*]+)\\\*"',
                             ISS.read_text(encoding="utf-8", errors="replace"), re.M))
    assert {"spooky_emu", "proc_modes", "cgc_emu", "cgcpf_emu"} <= folders
    for build in ("build_linux.sh", "build_macos.sh"):
        text = (INSTALLER / build).read_text(encoding="utf-8")
        carried = {m.group(1) for m in re.finditer(r'--add-data "\$ROOT_DIR/tools/([^":]+):tools/\1"', text)}
        # a folder also ships inside its parent (spike2_emu/icons)
        missing = [f for f in sorted(folders)
                   if not {f.replace("\\", "/"), f.split("\\")[0]} & carried]
        assert not missing, "%s does not carry tools/ %s" % (build, missing)


def test_the_jjp_rig_can_run_from_program_files():
    """Shipping it puts it at ``C:\\Program Files\\Pinball Asset Decryptor\\
    tools\\jjp_emu``: read-only for the user, and a SPACE in every path.

    The Spike 2 rig carries both checks (test_spike2_emu_paths.py); the JJP
    rig spells its own directory ``$HERE``, which that lint does not read.
    """
    from tests.test_spike2_emu_paths import _unquoted

    rig = REPO / "tools" / "jjp_emu"
    split = re.compile(r"(?<=[ \t])\$\{?(?:HERE|SRC|BUILD|SEL|JJP_[A-Z_]+)\}?/")
    write = re.compile(r"""(?:>>?|\btee(?:\s+-a)?|\s-o)\s*"?\$\{?HERE\}?/""")
    pywrite = re.compile(r"""open\(\s*os\.path\.join\(\s*HERE\s*,[^)]*\)\s*,"""
                         r"""\s*['"][wa]""")
    bad = []
    for path in sorted(rig.glob("*.sh")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            if split.search(_unquoted(line)):
                bad.append("%s:%d: unquoted path: %s" % (path.name, n, line.strip()))
            if write.search(line):
                bad.append("%s:%d: writes into the rig: %s"
                           % (path.name, n, line.strip()))
    for path in sorted(rig.glob("*.py")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pywrite.search(line):
                bad.append("%s:%d: writes into the rig: %s"
                           % (path.name, n, line.strip()))
    assert not bad, "\n  ".join(["the JJP rig breaks once installed:"] + bad)


def test_wsl_probe_does_not_traverse_the_windows_path():
    """A WSL probe must be a shell builtin, not `wsl -- which <prog>`.

    `wsl -- <prog>` runs with no shell, so it searches WSL's appended WINDOWS
    PATH as well — the traversal that made the GDRE probe report a tool
    missing on a machine that had it — and `which` is a program (debianutils)
    that a slim distro image need not carry at all, on which EVERY package
    here would read as missing.  The rig answers this question with
    `command -v` (setupcheck.sh's _have); so does the installer now, so the
    two cannot disagree about what is installed."""
    ps1 = PS1.read_text(encoding="utf-8")
    body = ps1.split("function Test-WslPkg", 1)[1].split("\n        }", 1)[0]
    assert "command -v" in body, (
        "Test-WslPkg no longer probes with `command -v`")
    assert not re.search(r"wsl[^\n]*--\s+which\b", body), (
        "Test-WslPkg is back to `wsl -- which`, which searches the Windows "
        f"PATH too:\n{body}")


def test_the_windows_qemu_probe_accepts_ubuntu_2604s_interpreter():
    """★ PAD-139.  Ubuntu 26.04 ships the static interpreter as plain
    /usr/bin/qemu-arm (qemu-user) and has no qemu-arm-static at all, so a
    probe for that one name called a repaired machine MISSING.  Static
    matters: 24.04's qemu-user ships a DYNAMIC qemu-arm the rig cannot use.

    No `$` in it, because `wsl -- bash -c "..."` goes through the distro's
    default shell first and a variable would expand to nothing there."""
    lines = PS1.read_text(encoding="utf-8").splitlines()
    i = next(n for n, ln in enumerate(lines) if 'pkg="qemu-user-static"' in ln)
    entry = lines[i] + " " + lines[i + 1]
    probe = entry.split('probeCmd="', 1)[1].rsplit('"', 1)[0]
    assert probe.startswith("command -v qemu-arm-static || "), probe
    assert "test -x /usr/bin/qemu-arm" in probe, probe
    assert "! ldd /usr/bin/qemu-arm 2>&1 | grep -q '=>'" in probe, probe
    assert "$" not in probe, probe


@pytest.mark.skipif(not HAS_BASH, reason="no working bash")
def test_linux_installer_counts_a_provided_package_as_installed():
    """★ PAD-139.  `dpkg -s qemu-user-static` fails on Ubuntu 26.04 however
    well the emulator is installed - qemu-user-binfmt PROVIDES that name - so
    the summary said MISSING under a working install.  An installed package
    that provides the name is how apt itself counts it as met."""
    src = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8")
    start = src.index("pkg_installed() {")
    body = src[start:src.index("\n}\n", start) + 3]
    harness = r"""
tmp=$(mktemp -d) || exit 1
printf '#!/bin/sh\nexit 1\n' > "$tmp/dpkg"
printf '#!/bin/sh\nprintf "ii |qemu-user-static\\n"\nprintf "ii |\\n"\nprintf "rc |ffmpeg\\n"\nprintf "ii |qemu-user-binfmt (= 1:10.2.1), qemu-user-static-binfmt\\n"\n' > "$tmp/dpkg-query"
chmod +x "$tmp/dpkg" "$tmp/dpkg-query"
PATH="$tmp:$PATH"
PM=apt
for p in qemu-user-static ffmpeg qemu-user-static-binfmt qemu-user-binfmt qemu-user; do
    if pkg_installed "$p"; then echo "$p=yes"; else echo "$p=no"; fi
done
rm -rf "$tmp"
"""
    out = subprocess.run(["bash", "-s"], input=(body + harness).encode("utf-8"),
                         capture_output=True, timeout=60)
    said = out.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace") + said
    got = dict(ln.split("=", 1) for ln in said.splitlines() if "=" in ln)
    assert got == {"qemu-user-static": "yes", "ffmpeg": "no",
                   "qemu-user-static-binfmt": "yes",
                   "qemu-user-binfmt": "yes", "qemu-user": "no"}, said


def test_both_installers_offer_every_emulator_package_the_tab_names():
    """Regression guard — the native compiler was on nobody's list.

    The Emulate tab probes what a run needs (emulate_core._SETUP_TOOLS); the two
    installers are where a user who never opens that tab gets the same things.
    Those were three separate lists and they came apart: the rig compiles the
    ARM shim AND a native renderer, only the cross compiler was ever named, and
    a user with gcc-arm-linux-gnueabihf and no gcc watched the shim build and
    the run die on padglhost thirty seconds later.

    Derived from the tab, so a sixth prerequisite cannot go stale here the way
    the fifth did.  libc6-dev is part of it for the reason the JJP entry
    already records: gcc only *recommends* the headers."""
    from pinball_decryptor.webui.emulate_core import (_SETUP_OPTIONAL,
                                                      _SETUP_TOOLS)
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    linux = (INSTALLER / "install_prerequisites_linux.sh").read_text(
        encoding="utf-8", errors="replace")
    # The Stern block only, in both: `gcc` alone appears under JJP already, and
    # a match there would prove nothing about the Spike 2 user.
    ps1_stern = ps1.split('"Stern Pinball" = @{', 1)[-1]
    # [6] is Stern in every one of that script's parallel arrays, so scope to
    # the packages one — MFR_NAMES[6] would otherwise match and prove nothing.
    assert "MFR_PACKAGES=(" in linux, (
        "install_prerequisites_linux.sh lost its package manifest")
    linux_pkgs = linux.split("MFR_PACKAGES=(", 1)[1].split("\n)", 1)[0]
    linux_stern = [ln for ln in linux_pkgs.splitlines()
                   if ln.strip().startswith("[6]=")]
    assert linux_stern, "install_prerequisites_linux.sh lost its Stern package list"
    # _SETUP_OPTIONAL too: busybox-static costs the save states rather than the
    # run, but the installer is still where a user who never opens the tab gets
    # it - and that omission is exactly what made v0.126.0 refuse to start.
    #
    # EXCEPT WHAT APT CANNOT SUPPLY, which is the fourth field's whole job.
    # criu is on NO Ubuntu (`apt-cache policy criu` -> empty version table), so
    # it can only be built from source; putting that name in an installer's
    # package list would fail the whole apt-get and take the packages beside it
    # down with it.  getcriu.sh is where that one comes from, and the Emulate
    # tab's "Set up emulator..." is what runs it.
    rows = ([t + ("apt", "") for t in _SETUP_TOOLS] + list(_SETUP_OPTIONAL))
    for _key, pkg, _why, how, _feat in rows:
        if how != "apt":
            assert pkg not in ps1_stern and pkg not in linux_stern[0], (
                f"{pkg} is in an installer's apt list, and no Ubuntu "
                f"publishes it - that install can only fail")
            continue
        for name in pkg.split():
            assert name in ps1_stern, (
                f"install_prerequisites.ps1's Stern entry never installs "
                f"{name} — the Emulate tab needs it and Install Missing "
                f"will not supply it.")
            assert name in linux_stern[0], (
                f"install_prerequisites_linux.sh's Stern list never installs "
                f"{name} — the Emulate tab needs it.")


def test_windows_ships_and_repairs_the_emulator_speaker():
    """★ PAD-95 — the emulator's Windows sound player.

    A WSL run serves the guest's PCM to a WINDOWS Python that opens the sound
    device directly, because WSLg's own audio hop is measurably damaged
    (+16 dB of error against -14.8 dB for this path).  Nothing installed the
    one package that Python needs, so the app printed a pip command instead -
    and the PC that reported this had no `py` to run it with and no Python of
    its own at all.  It ships one: the bundled interpreter beside the app.

    BOTH SCRIPTS, because they answer for different machines.  build.ps1 seeds
    a FRESH install (the extras list, not requirements/requirements.txt: this is the only
    platform that can use it); install_prerequisites.ps1 is how an EXISTING
    install picks it up through the gear menu, which is exactly what the
    Emulate tab's notice now points at.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    ps1_stern = ps1.split('"Stern Pinball" = @{', 1)[-1]
    assert "sounddevice" in ps1_stern, (
        "install_prerequisites.ps1's Stern entry never installs sounddevice - "
        "the Emulate tab sends the user here for it.")
    if not WINDOWS_BUILD.exists():
        pytest.skip("build.ps1 not present in this checkout")
    assert "sounddevice" in _declared_packages(WINDOWS_BUILD), (
        "build.ps1 must install sounddevice into the bundled Python so a "
        "fresh Windows install has good emulator sound with nothing asked of "
        "the user.")


def test_stern_declares_ext4_grow_prereq_per_platform():
    """Regression guard — the blip-free WSL2 dependency was undeclared.

    v0.94.0's blip-free cave grows game_real through core/ext4_grow (WSL2 on
    Windows, e2fsprogs on macOS), but the Stern plugin never declared that
    dependency, so the GUI said "All prerequisites OK" on machines whose every
    build silently fell back to the scrap-remains standard build -- a tester
    burned two hardware tests on a fallback card (Elvira spinner, 2026-07-30).
    The declaration is platform-built; check all three branches directly."""
    from pinball_decryptor.plugins.stern.manufacturer import _ext4_grow_prereqs

    (win,) = _ext4_grow_prereqs("win32")
    assert win.name == "WSL2" and win.where == "wsl"
    # Must mirror the probe ext4_grow.available() actually runs on the write
    # path so the indicator can never disagree with it.  That probe is
    # LOOP_PROBE (losetup), NOT bare reachability: a WSL 1 distro answers
    # `echo ok` as root while owning zero loop devices, so the strip said
    # "All prerequisites OK" on a machine where every grow failed after the
    # card's .sidx was already rewritten (PAD-13, a 489-video write that
    # shipped nothing).
    from pinball_decryptor.core.ext4_grow import LOOP_PROBE
    assert win.probe == LOOP_PROBE
    assert "losetup" in win.probe
    # The reason names both riders.  Video leads since v0.104.0 (blip-free went
    # opt-in), but blip-free must stay named: a build that opts back in still
    # falls back to the scrap-remains card without this, silently.
    assert "video" in win.reason and "blip-free" in win.reason.lower()
    # SD card size grows the games partition through the same loop device
    # (card_size.check_tools), so the WSL2 row names it too.
    assert "SD card size" in win.reason
    assert "wsl --install" in win.install_hint
    # And the hint must carry the WSL 1 -> 2 conversion, the actual fix on
    # the machines this probe newly catches.
    assert "wsl --set-version" in win.install_hint

    (mac,) = _ext4_grow_prereqs("darwin")
    assert mac.name == "e2fsprogs" and mac.where == "host"
    # ... but not the macOS row: SD card size isn't offered there at all
    # (card_size.supported), so e2fsprogs can't be what it waits on.
    assert "SD card size" not in mac.reason
    # The probe must search every keg-only location _find_e2fsprogs does --
    # e2fsprogs is keg-only in Homebrew, so a bare PATH check reports it
    # missing on a machine where ext4_grow works fine.
    from pinball_decryptor.core import ext4_grow  # noqa: F401  (location source)
    for d in ("/opt/homebrew/opt/e2fsprogs/sbin",
              "/usr/local/opt/e2fsprogs/sbin", "/opt/local/sbin"):
        assert d in mac.probe, f"macOS probe must search {d}"
    assert "brew install e2fsprogs" in mac.install_hint

    # Native Linux takes the debugfs route too (PAD-314: a loop mount needs root a
    # desktop app cannot ask for), so it declares e2fsprogs, looked for in /sbin
    # and /usr/sbin, which Debian keeps off a user's PATH.
    (lin,) = _ext4_grow_prereqs("linux")
    assert lin.name == "e2fsprogs" and lin.where == "host"
    assert "/sbin/debugfs" in lin.probe and "/usr/sbin/debugfs" in lin.probe
    assert "apt install e2fsprogs" in lin.install_hint

    # And the live registry actually carries the current platform's entry in
    # the Spike 2 (default-era) strip.
    import sys as _sys
    from pinball_decryptor.core.registry import get_manufacturer, load_plugins
    load_plugins()
    stern = get_manufacturer("stern")
    was = stern._era                 # a window test before this one may have left another era picked
    stern.set_era("spike2")
    try:
        names = [p.name for p in stern.prerequisites]
    finally:
        stern.set_era(was)
    if _sys.platform == "win32":
        assert "WSL2" in names
    elif _sys.platform == "darwin":
        assert "e2fsprogs" in names


def test_windows_installer_requires_wsl_for_stern():
    """The installer's Stern entry must pull in the WSL2 + Ubuntu framework.

    Companion to the plugin-side declaration above: WslPackages = @() meant a
    Stern user who dutifully ran Install Prerequisites still had no WSL2, and
    the framework step only runs when a selected manufacturer lists at least
    one WSL package."""
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    stern = ps1.split('"Stern Pinball" = @{', 1)[1].split("PipPackages", 1)[0]
    assert "losetup" in stern, (
        "The Stern entry lists no WSL package, so the installer never offers "
        "the WSL2 + Ubuntu framework to Stern users -- blip-free callouts "
        "then silently fall back on every Windows machine without WSL2.")


def test_installer_checks_the_default_distro_is_wsl2():
    """Regression guard — PAD-73 (the app and the installer disagreed).

    `wsl --status` exits 0 and losetup is present on a WSL 1 machine, so
    the installer reported WSL2, Ubuntu and util-linux all green while the
    app's own strip reported WSL2 missing — the app probes the loop device
    a WSL 1 distro can never provide.  A user ping-ponged between "it says
    I don't have WSL" and "the fixer says it's already installed".  The
    installer must read the VERSION column and say so.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "Get-WslDefaultDistro" in ps1 and "wsl -l -v" in ps1, (
        "install_prerequisites.ps1 must read `wsl -l -v` to learn whether "
        "the distro our probes run in is WSL 1 — `wsl --status` answers "
        "0 either way, which is how a WSL 1 machine got an all-green "
        "report from a run that fixed nothing (PAD-73).")
    assert "wsl --set-version" in ps1, (
        "install_prerequisites.ps1 must name (and offer) the conversion "
        "-- reinstalling WSL cannot give a WSL 1 distro loop devices.")
    # And the check must actually be wired to a manufacturer that needs a
    # loop device, or it never runs for the users who hit this.
    for mfr in ('"Stern Pinball" = @{', '"Jersey Jack Pinball" = @{'):
        entry = ps1.split(mfr, 1)[1].split("HostPackages", 1)[0]
        assert 'probe="losetup"' in entry, (
            f"{mfr} declares no losetup probe, so the WSL-version check "
            f"(gated on it) never runs for that manufacturer -- both "
            f"plugins loop-mount an image and declare the loop "
            f"prerequisite app-side.")


def test_installer_names_a_registered_distro_that_does_not_answer():
    """Regression guard — PAD-113 (the app and the installer disagreed again).

    A distro that is registered and no longer starts fails ``Test-WslHasApt``
    exactly like a machine with no distro at all, so the installer went
    straight to "no usable distro yet" and installed a second Ubuntu without
    a word about the one that broke.  The reporter's own distro had stopped
    starting after an in-place release upgrade; nothing in either half of the
    app said so, and he spent the round-trip converting a WSL 2 distro to
    WSL 2.  The installer must read the registration list and name it."""
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "Get-WslRegisteredDistros" in ps1 and "wsl -l -q" in ps1, (
        "install_prerequisites.ps1 must ask whether a distro is REGISTERED "
        "before deciding that nothing is installed -- `wsl --status` and an "
        "apt probe cannot tell 'never installed' from 'stopped starting'.")
    assert "REGISTERED, BUT NOT ANSWERING" in ps1, (
        "the installer installs a second distro in that state and says "
        "nothing about the first, which is the one the user's files are in.")
    assert "wsl --export" in ps1, (
        "a user whose distro stopped starting must be told his files are "
        "still retrievable before anything else is installed.")


def test_reboot_banner_names_the_start_menu_shortcut():
    """Regression guard — PAD-16 (user looped on the WSL2 reboot step).

    The post-install banner used to say "Re-run this script from the
    Start Menu" without naming the shortcut; the user couldn't find it,
    re-ran the setup .exe instead, and got the identical banner again.
    The banner must name the exact Start Menu entry — and that entry
    must actually exist in the .iss [Icons] section, so a shortcut
    rename can't silently strand the banner text.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    iss = ISS.read_text(encoding="utf-8", errors="replace")
    shortcut = "Install Prerequisites"
    icon_lines = [ln for ln in iss.splitlines()
                  if ln.startswith("Name:") and shortcut in ln]
    assert icon_lines, (
        "pinball_decryptor.iss no longer creates the 'Install "
        "Prerequisites' Start Menu shortcut — the .ps1 reboot banner "
        "points users at it by name.")
    assert shortcut in ps1, (
        "install_prerequisites.ps1's restart banner must name the "
        "'Install Prerequisites' Start Menu shortcut — 'Re-run this "
        "script from the Start Menu' is what left the PAD-16 user "
        "unable to find it.")
    assert "Re-run this script" not in ps1, (
        "the vague 'Re-run this script' wording is back — name the "
        "Start Menu shortcut instead (PAD-16).")


def test_wsl_install_detects_missed_restart():
    """Regression guard — PAD-16 (re-run before the restart).

    `wsl --install` only takes effect after a real Windows restart.  A
    re-run before that restart used to re-run `wsl --install` and print
    the same "reboot required" banner, giving the user no clue that the
    restart itself was the missing step — an endless-looking loop.  The
    installer must remember which boot session ran `wsl --install`
    (LastBootUpTime marker: it only changes on a real restart, not a
    Fast Startup shut down) and tell a same-session re-run plainly that
    Windows has not been restarted yet.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "LastBootUpTime" in ps1, (
        "install_prerequisites.ps1 must key its restart-pending marker "
        "on LastBootUpTime — it only changes on a real restart, which "
        "is the event WSL2 setup waits for (Fast Startup 'Shut down' "
        "resumes the same session).")
    assert "wsl_restart_pending" in ps1, (
        "install_prerequisites.ps1 must persist a restart-pending "
        "marker so a pre-restart re-run can say 'you haven't restarted "
        "yet' instead of silently re-running wsl --install (PAD-16).")
    assert "been restarted" in ps1, (
        "the same-session re-run path must tell the user Windows has "
        "not been restarted yet — that message is the whole point of "
        "the marker (PAD-16).")


def test_wsl_install_flags_are_capability_detected():
    """Regression guard — PAD-19 ("wsl --install exit -1", nothing installed).

    Older inbox wsl.exe builds (pre-Store WSL) reject options they don't
    know by printing usage and exiting -1 WITHOUT installing anything.
    Releases through v0.104.1 hardcoded `wsl --install -d Ubuntu --no-launch`, so on those
    machines the Ubuntu step was a silent no-op: WSL2 reported OK, Ubuntu
    reported Missing, and the user was stranded (the PAD-19 reporter hit
    exactly this after the PAD-16/17 restart saga finally got WSL2 up).
    The installer must derive its optional wsl --install flags from what
    the machine's own wsl.exe advertises (`wsl --help`), never hardcode
    them, and must keep the --web-download fallback for machines whose
    Microsoft Store is broken or blocked.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "wsl --help" in ps1, (
        "install_prerequisites.ps1 must probe `wsl --help` to learn which "
        "--install flags this machine's wsl.exe supports — hardcoding "
        "--no-launch makes old inbox builds exit -1 without installing "
        "anything (PAD-19).")
    assert "Ubuntu --no-launch" not in ps1, (
        "install_prerequisites.ps1 hardcodes `--no-launch` onto the wsl "
        "--install command line again — older wsl.exe builds reject the "
        "unknown flag and install nothing (PAD-19). Gate it on the "
        "capability probe instead.")
    assert "--web-download" in ps1, (
        "install_prerequisites.ps1 lost the --web-download retry — that "
        "fallback is what rescues machines whose Microsoft Store is "
        "broken/blocked, the other common cause of a failed Ubuntu "
        "install.")


def test_ubuntu_install_failure_names_a_manual_route():
    """Regression guard — PAD-19 (dead-end failure hint).

    When the automatic Ubuntu install fails, the old FAIL line said
    'try: wsl --list --verbose' — a diagnostic that only re-confirms the
    distro is missing (the PAD-19 reporter dutifully ran it and was no
    further ahead). A failed install must instead name a manual route
    the user can actually follow: `wsl --install -d Ubuntu` in an admin
    PowerShell, or installing Ubuntu from the Microsoft Store app.
    """
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    assert "try: wsl --list --verbose" not in ps1, (
        "the dead-end 'try: wsl --list --verbose' failure hint is back — "
        "it only re-confirms the distro is missing. Name the manual "
        "install routes instead (PAD-19).")
    # The distro is the script's own $PadKnownGoodDistro since PAD-114 - the
    # release the app is TESTED on rather than the tracking name, which gives
    # whichever LTS is current that month - so the route is checked as the
    # format string it now is.  Which release that is stays the app's
    # constant, held there by tests/test_emulate_tab.py.
    assert "wsl --install -d {0}" in ps1 and "$PadKnownGoodDistro" in ps1, (
        "the Ubuntu failure path must spell out the manual command "
        "(`wsl --install -d <the release this installs>`) so a stranded user "
        "can finish the install without this script.")
    assert "Microsoft Store" in ps1, (
        "the Ubuntu failure path must offer the Microsoft Store app as "
        "the no-command-line fallback route.")


# ---------------------------------------------------------------------------
# PAD-164: a wsl.exe that will not install the name we ask for
# ---------------------------------------------------------------------------
#: The catalogue an inbox (pre-Store) wsl.exe answers `--list --online` with.
#: Real shape: two preamble sentences, a header whose column titles are
#: localized, then NAME / FRIENDLY NAME rows — and no 24.04, which is the
#: whole of the reporter's problem.
_LEGACY_ONLINE = """The following is a list of valid distributions that can be installed.
Install using 'wsl.exe --install -d <Distro>'.

NAME            FRIENDLY NAME
Ubuntu          Ubuntu
Debian          Debian GNU/Linux
kali-linux      Kali Linux Rolling
Ubuntu-18.04    Ubuntu 18.04 LTS
Ubuntu-20.04    Ubuntu 20.04 LTS
Ubuntu-22.04    Ubuntu 22.04 LTS
openSUSE-Tumbleweed openSUSE Tumbleweed
"""

_MODERN_ONLINE = _LEGACY_ONLINE.replace(
    "Ubuntu-22.04    Ubuntu 22.04 LTS\n",
    "Ubuntu-22.04    Ubuntu 22.04 LTS\nUbuntu-24.04    Ubuntu 24.04 LTS\n")

#: No --no-launch and no --web-download: the flags a wsl.exe old enough to
#: miss 24.04 has never heard of.  The PAD-19 capability probe reads this.
_LEGACY_HELP = """Usage: wsl.exe [Argument] [Options...] [CommandLine]

Arguments for managing Windows Subsystem for Linux:
    --install [Distro]
    --list, -l [Options]
    --set-default, -s <Distro>
    --status
    --update
"""

_FAKE_WSL = r'''"""A wsl.exe that answers like the PAD-164 reporter's."""
import os
import sys

MODE = os.environ.get("PAD164_MODE", "legacy")
ONLINE = os.environ.get("PAD164_ONLINE", "")
HELP = os.environ.get("PAD164_HELP", "")
a = sys.argv[1:]


def out(s, code=0):
    sys.stdout.write(s + "\n")
    sys.exit(code)


if "--help" in a:
    out(HELP)
if "--status" in a:
    # No WSL on this machine at all: the reporter's state, and the branch
    # that used to throw the install's exit code away.
    out("Windows Subsystem for Linux has no installed distributions.", 1)
if "--update" in a:
    # An inbox wsl.exe the Store build cannot reach: reports success, and
    # the catalogue it offers does not change.
    out("The most recent version of Windows Subsystem for Linux is already "
        "installed.")
if ("--list" in a or "-l" in a) and ("--online" in a or "-o" in a):
    if MODE == "nocatalogue":
        out("The service cannot be started.", 1)
    out(ONLINE)
if "--list" in a or "-l" in a:
    out("Windows Subsystem for Linux has no installed distributions.", 1)
if "--install" in a:
    want = None
    if "-d" in a and a.index("-d") + 1 < len(a):
        want = a[a.index("-d") + 1]
    names = [ln.split()[0] for ln in ONLINE.splitlines()
             if ln[:1].strip() and len(ln.split()) > 1]
    if want is not None and want not in names:
        out("Invalid distribution name: '%s'.\n"
            "To get a list of valid distributions, use 'wsl --list --online'.\n"
            "The parameter is incorrect." % want, 87)
    if MODE == "storefail":
        out("The operation could not be started because a required feature "
            "is not installed.", 1)
    out("%s has been installed.\n"
        "The requested operation is successful. Changes will not be "
        "effective until the system is rebooted." % (want or "Ubuntu"))
out("", 1)
'''


def _fake_wsl_dir(tmp_path):
    """A directory to put first on PATH, holding a fake wsl.exe."""
    fake = tmp_path / "fakewsl"
    fake.mkdir(exist_ok=True)
    (fake / "fakewsl.py").write_text(_FAKE_WSL, encoding="utf-8")
    (fake / "wsl.cmd").write_text(
        '@echo off\r\n"%s" "%%~dp0fakewsl.py" %%*\r\n' % sys.executable,
        encoding="ascii")
    # ...and a Unix-executable twin, so this runs under pwsh on the macOS /
    # Linux runners too (a .cmd is not executable there).
    wsl_sh = fake / "wsl"
    wsl_sh.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n'
                      % (sys.executable, (fake / "fakewsl.py").as_posix()),
                      encoding="ascii")
    try:
        wsl_sh.chmod(0o755)
    except OSError:
        pass
    return fake


def _run_ps(tmp_path, body, mode, online, name="h"):
    """Run `body` with the installer's own definitions in scope.

    Everything down to the last reporting helper is functions and constants,
    so dot-sourcing it has no effect beyond defining them — except the admin
    gate, which is cut out because a fake wsl.exe needs no admin.
    """
    ps1 = PS1.read_text(encoding="utf-8")
    defs = ps1[:ps1.index("\n", ps1.index("function Write-SKIP($n)")) + 1]
    gate = defs.index("$currentPrincipal = New-Object")
    defs = defs[:gate] + defs[defs.index('$ErrorActionPreference = "Continue"'):]
    block = tmp_path / ("defs_%s.ps1" % name)
    block.write_text(defs, encoding="utf-8")

    fake = _fake_wsl_dir(tmp_path)
    data = tmp_path / ("ProgramData_%s" % name)
    data.mkdir(exist_ok=True)
    harness = tmp_path / ("harness_%s.ps1" % name)
    harness.write_text(
        '$env:PATH = "%s" + [IO.Path]::PathSeparator + $env:PATH\n'
        '$env:ProgramData = "%s"\n'
        '$script:results = @()\n'
        '. "%s"\n%s\n' % (fake, data, block, body), encoding="utf-8")

    env = dict(os.environ)
    env["PAD164_MODE"] = mode
    env["PAD164_ONLINE"] = online
    env["PAD164_HELP"] = _LEGACY_HELP
    r = subprocess.run(
        [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(harness)],
        input=b"\n", capture_output=True, timeout=180, env=env)
    said = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    assert r.returncode == 0, (said, r.stderr.decode("utf-8", "replace"))
    return said, data


@pytest.mark.skipif(_powershell() is None, reason="PowerShell not available")
def test_wsl_install_asks_for_a_distro_name_this_machine_accepts(tmp_path):
    """★ PAD-164, the root cause.

    The pinned release (PAD-114) is a NAME, and a name is only installable if
    the machine's own wsl.exe has it in its catalogue.  An inbox wsl.exe
    carries an older one, and it validates -d BEFORE it enables anything, so
    `--install -d Ubuntu-24.04` there installs nothing at all:

        Invalid distribution name: 'Ubuntu-24.04'.
        To get a list of valid distributions, use 'wsl --list --online'.
        The parameter is incorrect.

    So the name is asked of the machine, not assumed.  The pin still wins
    wherever it is offered (that is PAD-114 and it must not regress); an old
    catalogue gets the newest Ubuntu release it does list; and a catalogue
    that cannot be read at all means "don't know", never "not offered", so
    the pin is kept and the retry ladder decides.
    """
    body = ('$p = Get-WslInstallPlan\n'
            'Write-Host ("distro=" + $p.Distro)\n'
            'Write-Host ("stale=" + $p.Stale)\n'
            'Write-Host ("args=" + ($p.InstallArgs -join " "))\n'
            'Write-Host ("online=" + ((Get-WslOnlineDistros) -join ","))\n')

    said, _ = _run_ps(tmp_path, body, "legacy", _LEGACY_ONLINE, name="old")
    assert "distro=Ubuntu-22.04" in said, (
        "on a wsl.exe whose catalogue stops at 22.04 the installer still "
        "asks for a name that machine will refuse (PAD-164):\n" + said)
    assert "stale=True" in said, said
    assert "args=--install -d Ubuntu-22.04" in said, said
    # The catalogue is read as names, not as prose: the two preamble
    # sentences must not come back as distros.
    online = [ln for ln in said.splitlines() if ln.startswith("online=")][0]
    assert "Ubuntu-22.04" in online and "Ubuntu" in online, online
    assert "The" not in online.replace("The following", "XX"), online
    assert "Install" not in online, online

    said, _ = _run_ps(tmp_path, body, "legacy", _MODERN_ONLINE, name="new")
    assert "distro=Ubuntu-24.04" in said, (
        "the pinned release must still be what a machine that offers it "
        "gets (PAD-114):\n" + said)
    assert "stale=False" in said, said

    said, _ = _run_ps(tmp_path, body, "nocatalogue", "", name="none")
    assert "distro=Ubuntu-24.04" in said, (
        "a catalogue that cannot be read means 'don't know' — the pin is "
        "kept and the retry ladder takes over:\n" + said)
    assert "stale=False" in said, said


@pytest.mark.skipif(_powershell() is None, reason="PowerShell not available")
def test_a_failed_wsl_install_is_not_reported_as_installed(tmp_path):
    """★ PAD-164, the loop the reporter was actually stuck in.

    The WSL2 branch that runs on a machine with NO WSL never looked at
    `wsl --install`'s exit code.  Whatever happened, it printed

        [INSTALLED] WSL2 + Ubuntu (restart required)

    and wrote the boot-session marker the app reads as "a restart is
    pending".  So a machine where the install failed outright was told to
    restart, came back, and got the identical green line — "I don't know how
    many times I tried", in the reporter's words.

    Runs the real branch against a fake wsl.exe rather than grepping the
    script, because the next version of this bug will not be spelled the same
    way.  Two machines: one whose catalogue is merely old (a distro it does
    offer gets installed), and one where every install fails (nothing is
    claimed, and nothing is left waiting on a restart).
    """
    ps1 = PS1.read_text(encoding="utf-8")
    section = ps1[ps1.index("$needsWsl = $wslPlan.Count -gt 0"):
                  ps1.index("# 2b. The repair for an apt")]
    (tmp_path / "section.ps1").write_text(section, encoding="utf-8")
    body = ('$wslPlan = @(@{ label="e2fsprogs/debugfs"; pkg="e2fsprogs";'
            ' probe="debugfs" })\n'
            '. "%s"\n'
            'Write-Host "--- results ---"\n'
            '$script:results | ForEach-Object { "{0}={1}" -f $_.Name, $_.Status }\n'
            % (tmp_path / "section.ps1"))

    # 1. The reporter's machine: an old catalogue, and an install that works
    #    once it is asked for a name that catalogue has.
    said, data = _run_ps(tmp_path, body, "legacy", _LEGACY_ONLINE, name="old")
    assert "Ubuntu-22.04" in said, said
    assert "[INSTALLED] WSL2 + Ubuntu-22.04 (restart required)" in said, (
        "the WSL2 step no longer names the release it installed:\n" + said)
    assert "Invalid distribution name" not in said, (
        "the installer still asks this machine's wsl.exe for a name it "
        "refuses (PAD-164):\n" + said)
    # A real install really is waiting on a restart, so the marker is written.
    assert any(p.is_file() for p in data.rglob("*")), (
        "a successful install must still record the boot session, or a "
        "pre-restart re-run cannot say the restart is the missing step "
        "(PAD-16):\n" + said)

    # 2. A machine where nothing can be installed at all.
    said, data = _run_ps(tmp_path, body, "storefail", _MODERN_ONLINE,
                         name="fail")
    assert "[INSTALLED]" not in said, (
        "an install that FAILED is still reported as installed — this is the "
        "PAD-164 loop:\n" + said)
    assert "WSL2 + Ubuntu (wsl --install exit" in said and "[MISSING]" in said, said
    assert "=Missing" in said, said
    # ...and nothing is waiting on a restart, so nothing says one is.
    assert "Restarting Windows will not change this" in said, (
        "a failed install must say so, rather than leave the user restarting "
        "for nothing:\n" + said)
    assert not any(p.is_file() for p in data.rglob("*")), (
        "a FAILED install still wrote the restart-pending marker, so the app "
        "and the next run both claim a restart is all that is missing "
        "(PAD-164):\n" + said)
    # The next step must not promise the distro either.
    assert "will install after the Windows restart" not in said, said


#: Shadows the real cmdlet so the machine under test answers, not this box.
#: PowerShell resolves functions before cmdlets, so defining this after the
#: definitions are in scope is enough.  -Online has to be a SWITCH: as a value
#: parameter it swallows the next argument, the call throws, and the probe's
#: catch answers "don't know" — which would quietly test nothing.
_FEATURE_STUB = """
function Get-WindowsOptionalFeature {
    param([switch]$Online, $FeatureName, $ErrorAction)
    [PSCustomObject]@{ FeatureName = $FeatureName; State = "%s" }
}
"""


@pytest.mark.skipif(_powershell() is None, reason="PowerShell not available")
def test_a_lying_restart_marker_does_not_cost_another_restart(tmp_path):
    """★ PAD-164, what the broken releases LEFT BEHIND.

    The restart marker (PAD-16) is a claim that `wsl --install` succeeded in
    this boot session, and every release up to this one wrote it whether the
    install had worked or not.  So the markers already on users' disks can be
    lies, and a fix that trusts them answers a machine that installed nothing
    with "you have not restarted yet" — the dead end, one release later.

    Windows settles it: `wsl --install` turns features ON, and a feature reads
    Disabled only if nothing ever enabled it.  Disabled plus a marker for this
    session means the marker is a lie, so the install runs instead.  Enabled
    (or a cmdlet that cannot answer) means the marker is believed and the
    restart really is the missing step, which must not regress.
    """
    ps1 = PS1.read_text(encoding="utf-8")
    section = ps1[ps1.index("$needsWsl = $wslPlan.Count -gt 0"):
                  ps1.index("# 2b. The repair for an apt")]
    (tmp_path / "section2.ps1").write_text(section, encoding="utf-8")

    def body(state):
        return (
            # The old release's marker: this boot session, nothing installed.
            'New-Item -ItemType Directory -Force '
            '(Split-Path -Parent $script:RestartMarker) | Out-Null\n'
            'Set-Content -LiteralPath $script:RestartMarker '
            '-Value (Get-BootSessionId)\n'
            + (_FEATURE_STUB % state) +
            '$wslPlan = @(@{ label="e2fsprogs/debugfs"; pkg="e2fsprogs";'
            ' probe="debugfs" })\n'
            '. "%s"\n' % (tmp_path / "section2.ps1"))

    # A boot id is what makes the marker comparable at all; without one
    # (non-Windows pwsh) the branch under test is unreachable and there is
    # nothing to assert.
    probe, _ = _run_ps(tmp_path, 'Write-Host ("boot=" + (Get-BootSessionId))',
                       "legacy", _LEGACY_ONLINE, name="boot")
    if "boot=" not in probe or probe.split("boot=")[1].strip() == "":
        pytest.skip("no boot session id on this platform")

    # Disabled: the marker cannot be true, so install rather than re-restart.
    said, _ = _run_ps(tmp_path, body("Disabled"), "legacy", _LEGACY_ONLINE,
                      name="lying")
    assert "waiting on a Windows restart" not in said, (
        "a marker left by a release that wrote it after a FAILED install "
        "still costs the user a pointless restart (PAD-164):\n" + said)
    assert "that install did not actually happen" in said, said
    assert "[INSTALLED] WSL2 + Ubuntu-22.04 (restart required)" in said, said

    # EnablePending: the install really did happen and the restart is the
    # missing step.  This is PAD-16 and it must survive the fix.
    said, _ = _run_ps(tmp_path, body("EnablePending"), "legacy",
                      _LEGACY_ONLINE, name="truthful")
    assert "[SKIP] WSL2 + Ubuntu (waiting on a Windows restart)" in said, (
        "a TRUE restart-pending marker is no longer believed, so the run "
        "reinstalls instead of naming the restart (PAD-16):\n" + said)
    assert "Installing WSL2 + Ubuntu" not in said, said


def test_iss_repairs_python_permissions():
    """Regression guard — faster-whisper [Errno 13], install-over fix.

    install_prerequisites.ps1 repairs the perms of the packages it
    pip-installs — but that script only runs when the user explicitly
    launches it. A user who simply installs a newer version over a
    broken one would never trigger it. So the Inno installer itself —
    which runs elevated on every (re)install — must repair the
    bundled-Python tree, making a plain install-over-the-top enough to
    fix an already-broken machine.

    The repair must use `icacls /reset` (not just /grant — see
    test_pip_step_fixes_read_permissions), target {app}\\python, and
    NOT be gated behind the optional `runprereqs` Task.
    """
    iss = ISS.read_text(encoding="utf-8", errors="replace")
    icacls_lines = [ln for ln in iss.splitlines()
                    if "icacls" in ln.lower()
                    and not ln.lstrip().startswith(";")]
    assert icacls_lines, (
        "pinball_decryptor.iss must run icacls on {app}\\python in [Run] "
        "so a plain install-over repairs an already-broken machine "
        "without the user re-running the prerequisites installer.")
    joined = "\n".join(icacls_lines)
    assert "/reset" in joined, (
        "the .iss icacls repair must use /reset — a plain /grant cannot "
        "override a DENY ACE or broken inheritance.")
    assert "{app}\\python" in joined, (
        "the .iss icacls repair must target {app}\\python (the bundled "
        "interpreter + the pip-installed packages under it).")
    assert "S-1-5-32-545" in joined, (
        "the .iss icacls repair must also grant the Users group "
        "(SID S-1-5-32-545) read access.")
    assert not any("Tasks:" in ln for ln in icacls_lines), (
        "the .iss icacls repair must NOT be gated behind an optional "
        "Task — it has to run on every install, including install-over, "
        "which is the whole point of moving the fix into the installer.")


LAUNCHER_VBS = INSTALLER / "launcher.vbs"


def test_windows_launcher_does_not_elevate():
    """PAD-1563 (GitHub issue #46): the app starts WITHOUT Administrator.

    It used to start every launch elevated (the "runas" verb, one UAC prompt
    per launch) because reading a game SSD directly needs it.  The jobs that
    need Administrator now ask for it themselves, and Direct-SSD offers
    Restart as administrator, so launcher.vbs starts pythonw plainly."""
    src = LAUNCHER_VBS.read_text(encoding="utf-8", errors="replace")
    code = "\n".join(ln for ln in src.splitlines()
                     if not ln.lstrip().startswith("'"))
    assert "ShellExecute" in code and '"open", 1' in code
    assert '"runas"' not in code, (
        "launcher.vbs elevates again: every launch asks for UAC (issue #46)")
    assert "On Error Resume Next" in code, (
        "launcher.vbs must swallow a ShellExecute error rather than show a "
        "Windows Script Host error dialog.")


def test_installer_reopens_the_app_unelevated():
    """The installer runs elevated, and what it starts inherits that unless
    told otherwise: the post-install launch and an in-app update's relaunch
    run as the user who started setup, so the app comes back unelevated."""
    iss = ISS.read_text(encoding="utf-8", errors="replace")
    runs = [ln for ln in iss.splitlines()
            if ln.startswith("Filename:") and "launcher.vbs" in ln]
    assert len(runs) == 2, runs
    for ln in runs:
        assert "runasoriginaluser" in ln, ln


def test_iss_shortcuts_route_through_launcher():
    """Every app shortcut the installer creates must point at
    launcher.vbs — a shortcut aimed straight at pythonw.exe would
    silently bypass the launcher (its arguments, its shown window)."""
    iss = ISS.read_text(encoding="utf-8", errors="replace")
    app_icon_lines = [ln for ln in iss.splitlines()
                      if ln.startswith("Name:") and "icon.ico" in ln]
    assert app_icon_lines, (
        "no app shortcuts found in the .iss [Icons] section — has the "
        "shortcut layout changed?")
    for ln in app_icon_lines:
        assert "launcher.vbs" in ln, (
            f"installer shortcut bypasses launcher.vbs: {ln}")


DOCKERFILES = sorted((REPO / "pinball_decryptor" / "plugins").glob("*/Dockerfile"))


@pytest.mark.parametrize("dockerfile", DOCKERFILES,
                         ids=lambda p: p.parent.name)
def test_dockerfile_copy_sources_exist(dockerfile):
    """Regression guard — JJP macOS dead-on-arrival (TonyScoots report).

    The macOS DockerExecutor builds these images with the Dockerfile's
    own directory as the build context.  A COPY of a path that isn't in
    that directory makes `docker build` fail, which surfaces as
    "Missing prerequisites: partclone, xorriso" (the tools live inside
    the image, so a failed build reads as missing tools).

    The JJP Dockerfile shipped with `COPY jjp_decryptor/ ...` — a
    directory that only existed in the old standalone repo, never in the
    unified app's build context — so the image NEVER built on macOS and
    JJP extract was impossible there.  Verify every COPY source exists.
    """
    ctx = dockerfile.parent
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.upper().startswith("COPY "):
            continue
        # COPY <src>... <dest> — last token is the destination.
        parts = stripped.split()[1:]
        srcs = parts[:-1]
        for src in srcs:
            src = src.rstrip("/")
            assert (ctx / src).exists(), (
                f"{dockerfile.parent.name}/Dockerfile COPYs '{src}', which "
                f"does not exist in the build context ({ctx}). `docker build` "
                f"will fail and the macOS app will report the in-image tools "
                f"as missing prerequisites.")


@pytest.mark.parametrize("dockerfile", DOCKERFILES,
                         ids=lambda p: p.parent.name)
def test_dockerfile_has_no_hijacking_entrypoint(dockerfile):
    """The DockerExecutor runs each image with an explicit command
    (`sleep infinity`) and `docker exec`s tool commands into it.  An
    ENTRYPOINT prepends to that command, so `ENTRYPOINT ["python3",
    "-m", "jjp_decryptor.cli"]` would turn the run command into
    `python3 -m jjp_decryptor.cli sleep infinity` — the container exits
    immediately and every later `docker exec` fails.  The image must be
    a plain toolbox (no ENTRYPOINT, or a shell CMD)."""
    has_entrypoint = any(
        line.strip().upper().startswith("ENTRYPOINT")
        for line in dockerfile.read_text(encoding="utf-8").splitlines())
    assert not has_entrypoint, (
        f"{dockerfile.parent.name}/Dockerfile declares an ENTRYPOINT — the "
        f"macOS executor runs the image with `sleep infinity` and execs into "
        f"it, so an ENTRYPOINT hijacks that command and the container dies "
        f"on start. Use `CMD [\"bash\"]` instead.")


def test_gdre_prereq_probe_matches_install_location():
    """Regression guard — GDRE prereq false-negative (tester report).

    The BOF gdre_tools prerequisite probe must check the canonical path
    install_gdre.sh writes to (/opt/gdre_tools), NOT `which gdre_tools`
    — a PATH lookup that traverses WSL's appended Windows PATH and
    failed intermittently even with GDRE correctly installed.
    """
    gdre_sh = (INSTALLER / "install_gdre.sh").read_text(
        encoding="utf-8", errors="replace")
    assert "/opt/gdre_tools" in gdre_sh, (
        "install_gdre.sh no longer installs to /opt/gdre_tools — the "
        "BOF gdre_tools probe must be updated to match.")

    from pinball_decryptor.core.registry import (load_plugins,
                                                 get_manufacturer)
    load_plugins()
    bof = get_manufacturer("bof")
    probe = next(p.probe for p in bof.prerequisites
                 if p.name == "gdre_tools")
    assert "/opt/gdre_tools" in probe, (
        "BOF gdre_tools probe must check /opt/gdre_tools — the path "
        "install_gdre.sh installs to.")
    assert "which " not in probe, (
        "BOF gdre_tools probe uses `which` again — a PATH lookup inside "
        "WSL is slow/flaky; test the install path directly.")


# ------------------------------------------------ what a build is made of --

@pytest.mark.parametrize("name", sorted(REQ_FILES), ids=lambda n: n)
def test_every_dependency_is_pinned_to_one_version(name):
    """`>=` is not a pin: it means two builds of the SAME app version can
    bundle different libraries, so what a user runs is whatever pip resolved
    the day CI ran — which is the same failure as compiling the emulator on
    their machine, one layer up.  Upgrading is an edit here plus a test run,
    not something that happens to us."""
    path = REPO / name
    assert path.is_file(), "%s (%s) is missing" % (name, REQ_FILES[name])
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        assert "==" in line, (
            "%s pins nothing in %r — every dependency needs an exact version"
            % (name, line))


def test_no_build_script_installs_a_package_the_pinned_files_do_not_carry():
    """One list, not five.  This set was typed into three release jobs and
    three build scripts, which is how a dependency ends up on one platform
    only; a name that reappears on a pip line here would be unpinned and
    invisible to the guard above."""
    pinned = set()
    for name in REQ_FILES:
        pinned |= _requirement_names(REPO / name)
    # setuptools/wheel bootstrap pip itself into the embedded interpreter
    # before any requirement file can be read, and pytest's own runner deps
    # are the test workflow's, not a shipped app's.
    allowed = pinned | {"setuptools", "wheel", "pip", "pytest", "pytest-xdist",
                        "pycryptodome"}
    for script in list(PYINSTALLER_BUILD_SCRIPTS) + [WINDOWS_BUILD]:
        if not script.exists():
            continue
        extra = {n for n in _declared_packages(script) if n not in allowed
                 and not n.endswith(".txt") and "/" not in n}
        assert not extra, (
            "%s installs %s outside the pinned requirement files"
            % (script.name, sorted(extra)))


# ------------------------------------------- what uninstalling leaves behind --

def test_the_uninstaller_offers_to_remove_everything_the_app_put_outside_itself(
        monkeypatch):
    """Since the app brings its own Linux, the biggest thing it installs is
    not in its own folder: a registered WSL distro, a work disk measured in
    gigabytes, and the downloads that built them.  Inno removes none of that
    on its own, so an uninstall used to leave a machine's owner believing the
    app was gone while gigabytes of it stayed.

    The paths are asserted against the code that CREATES them, not written
    out here a second time: three constants in three modules, and an
    uninstaller naming a fourth spelling of any of them would delete nothing
    and say nothing.

    ASKED AS WINDOWS, whatever machine this runs on.  The installer is a
    Windows artifact and its paths have to match on the Linux and macOS
    runners too - the first version of this read the real LOCALAPPDATA, which
    made it a test of the runner rather than of the code, green on Windows
    and red on the other two."""
    from pinball_decryptor.core import payloads, rigdata, runtime

    local = "C:" + chr(92) + "Users" + chr(92) + "t" + chr(92) + "AppData" \
        + chr(92) + "Local"
    monkeypatch.setenv("LOCALAPPDATA", local)
    for var in ("PAD_RUNTIME_DIR", "PAD_DATA_DISK", "PAD_PAYLOAD_DIR"):
        monkeypatch.delenv(var, raising=False)
    # cache_root() is the one of the three that branches on the platform.
    monkeypatch.setattr(payloads.sys, "platform", "win32")

    text = ISS.read_text(encoding="utf-8", errors="replace")

    def as_inno(path):
        assert path.startswith(local), (
            "%s is no longer under LOCALAPPDATA, so the uninstaller's "
            "localappdata spelling cannot reach it" % path)
        # os.path.join joins with "/" off Windows; the .iss is spelled with
        # backslashes, so the tail is normalised before it is compared.
        return "{localappdata}" + path[len(local):].replace("/", chr(92))

    for what, path in (("the runtime", runtime.install_dir()),
                       ("the work disk", rigdata.disk_path()),
                       ("the download cache", payloads.cache_root())):
        assert as_inno(path) in text, (
            "the uninstaller does not name %s (%s), so uninstalling "
            "leaves it on the disk" % (what, as_inno(path)))

    # The distro is UNREGISTERED, not just deleted: removing the folder alone
    # leaves WSL holding a registry entry for a distro whose disk is gone,
    # which the user then has to clean up by hand.
    assert "--unregister %s" % runtime.DISTRO in text
    # ...and the work disk is detached before the file is removed, because WSL
    # holds it open while it is attached.
    assert "--unmount" in text
    # Both are QUESTIONS.  An uninstall that silently deleted a user's
    # extracted games would be a data loss, not a cleanup.
    assert text.count("MB_YESNO") >= 2
    # And a silent uninstall, which cannot answer them, removes nothing extra.
    assert "UninstallSilent" in text


def test_no_pascal_comment_in_the_iss_contains_a_brace():
    """In Inno's Pascal, ``{`` opens a comment and the FIRST ``}`` closes it -
    so a constant written into prose, ``{localappdata}`` say, ends the comment
    early and everything after it is parsed as code.

    The compiler's whole account of this is ``'BEGIN' expected`` on a line of
    English, and there is no Inno on a developer's machine to hear it from -
    it costs a CI round trip on a release build to find out.  That is what
    this test is for: it happened once, to the uninstall block, and the
    symptom was a release that would not build.

    Scanned rather than grepped, because a brace inside a STRING is ordinary
    and correct - the code is full of ExpandConstant calls that need them;
    only a brace inside a comment is the fault.
    """
    text = ISS.read_text(encoding="utf-8", errors="replace")
    code = text[text.index("[Code]"):]
    line, col = code[:0].count("\n") + 1, 0
    in_string = in_comment = False
    comment_started_at = 0
    offenders = []
    i = 0
    while i < len(code):
        ch = code[i]
        if ch == "\n":
            line += 1
        if in_comment:
            if ch == "{":
                offenders.append(line)
            elif ch == "}":
                in_comment = False
        elif in_string:
            if ch == "'":
                in_string = False
        elif ch == "'":
            in_string = True
        elif ch == "/" and code[i:i + 2] == "//":
            nl = code.find("\n", i)
            if nl < 0:
                break
            line += 1
            i = nl + 1
            continue
        elif ch == "{":
            in_comment = True
            comment_started_at = line
        i += 1
    assert not offenders, (
        "these lines of pinball_decryptor.iss put a brace inside a Pascal "
        "comment, which ends the comment there and makes the rest of the "
        "sentence into code: lines %s (offsets within the [Code] section). "
        "Write the constant's name without braces."
        % ", ".join(str(n) for n in offenders))
    assert not in_comment, (
        "a Pascal comment opened at line %d of the [Code] section and is "
        "never closed" % comment_started_at)


def test_no_two_string_literals_in_the_iss_are_joined_by_nothing():
    """Pascal does not concatenate adjacent string literals the way C does.

    A message split over several lines therefore needs a ``+`` on every one
    of them, and a missing one is reported as a bare ``Syntax error.`` on the
    following line - by a compiler that only exists on the build runner.
    That cost a release-build round trip once already, on the uninstall
    prompts, immediately after the brace-in-a-comment above.

    The rule this checks is narrow and exact: a line whose last character
    closes a string, followed by a line that opens one.  Anything ending in
    an operator, a comma or a bracket is a continuation and is fine.
    """
    text = ISS.read_text(encoding="utf-8", errors="replace")
    code = text[text.index("[Code]"):].splitlines()
    offenders = []
    for i in range(len(code) - 1):
        here, nxt = code[i].rstrip(), code[i + 1].strip()
        if not here.endswith("'") or here.endswith("''"):
            continue
        # A line that is only a comment, or that opens one, is not code.
        if here.lstrip().startswith(("{", "//")):
            continue
        if nxt.startswith("'"):
            offenders.append(here.strip()[:50])
    assert not offenders, (
        "these string literals in pinball_decryptor.iss are followed by "
        "another with no '+' between them, which Inno rejects as a syntax "
        "error on the NEXT line: %s" % "; ".join(offenders))


# --------------------------------------------------------------------------
# ...and the two places the installer has to agree with the app about
# --------------------------------------------------------------------------

def test_the_prereq_installer_only_targets_a_runtime_the_app_will_use():
    """★ THE VERSION HAS TO MATCH, not merely be present.

    The app REFUSES a runtime whose stamp is not the number it expects:
    ``runtime.wsl_distro()`` answers None and every command goes to the
    machine's default distro.  This script asked only whether a
    ``runtime_version`` field existed at all, so on an updating machine - which
    is every machine that had the runtime before this app version - the two
    disagreed: the app ran in the user's own distro while the installer put apt
    packages into PAD-Runtime.  The user presses the thing that is meant to fix
    their setup, waits, and the red rows stay red, because the tools went to a
    Linux nothing runs in.
    """
    from pinball_decryptor.core import runtime

    body = PS1.read_text(encoding="utf-8", errors="replace")

    m = re.search(r"\$script:PadRuntimeVersion\s*=\s*(\d+)", body)
    assert m, "install_prerequisites.ps1 does not pin a runtime version at all"
    assert int(m.group(1)) == runtime.RUNTIME_VERSION, (
        "the installer targets runtime version %s and the app expects %s, so "
        "one of them is aiming at a Linux the other will not use"
        % (m.group(1), runtime.RUNTIME_VERSION))

    # And the probe must actually COMPARE it. A pinned constant nothing reads
    # is worse than none: it reads as covered.
    probe = body[body.index("function Get-PadRuntimeDistro"):]
    probe = probe[:probe.index("\n}")]
    assert "PadRuntimeVersion" in probe, (
        "Get-PadRuntimeDistro does not compare the version it found against "
        "the one this build expects")
    assert "runtime_version" in probe and r"(\d+)" in probe, (
        "the version is not captured out of the manifest, so there is nothing "
        "to compare against: %s" % probe[-400:])


def test_the_uninstaller_does_not_call_the_runtime_not_your_data():
    """★ IT IS NOT ALWAYS "not your data", AND THE USER CANNOT CHECK.

    The rigs keep extracted games, cached cards and SAVE-STATE SLOTS on the
    work disk - but only when there IS one, and only the Spike 1 tab ever made
    it.  A machine that never made that disk keeps all of it INSIDE the distro
    this prompt offers to delete.  A save state is something a person made and
    cannot get back, so the sentence in front of an irreversible delete may not
    tell them it is not theirs.
    """
    body = ISS.read_text(encoding="utf-8", errors="replace")
    i = body.index("Also remove the Linux this app installed")
    prompt = body[i:i + 900]

    assert "not your data" not in prompt, (
        "the runtime prompt still tells the user the distro holds nothing of "
        "theirs, immediately before deleting it:\n" + prompt[:400])
    assert "SAVE STATES" in prompt, (
        "the prompt does not name what can be inside:\n" + prompt[:400])

    # The work-disk prompt was always honest; it must stay that way.
    j = body.index("Also delete the emulator")
    disk = body[j:j + 700]
    assert "YOUR work" in disk and "cannot be undone" in disk, disk[:400]


@pytest.mark.parametrize("vbs", [INSTALLER / "launcher.vbs", REPO / "launch.vbs"],
                         ids=lambda p: p.name)
def test_the_launchers_start_the_app_shown(vbs):
    """v1.0.0 / v1.0.1 were yanked for this: Windows applies a program's
    start state to the FIRST window it shows, the web app's first window is
    its main window, and a launcher passing 0 (hidden) left it created and
    never visible.  The show argument must be 1."""
    src = vbs.read_text(encoding="utf-8", errors="replace")
    code = [ln for ln in src.splitlines() if not ln.lstrip().startswith("'")]
    runs = [ln for ln in code if ".Run " in ln or '"open"' in ln]
    assert runs, "no launch line found in %s" % vbs.name
    for ln in runs:
        assert not re.search(r",\s*0\s*(,|$)", ln.strip()), ln
        assert re.search(r",\s*1\s*(,|$)", ln.strip()), ln


def test_the_window_shows_itself_whatever_it_was_started_with():
    """...and the app does not rely on the launcher: once the page loads on
    Windows it shows its window, which a hidden start cannot swallow twice."""
    src = (REPO / "pinball_decryptor" / "webui" / "host.py").read_text(
        encoding="utf-8")
    loaded = src[src.index("def _on_loaded():"):]
    loaded = loaded[:loaded.index("win.events.loaded")]
    assert 'sys.platform == "win32"' in loaded and "win.show()" in loaded


# --- PAD-661: an Ubuntu that logs in as root -------------------------------

WSL_USER_SH = INSTALLER / "wsl_default_user.sh"

#: Fake system commands for wsl_default_user.sh, so it runs without root and
#: without touching the machine's own accounts.  passwd/group live in $T.
_USER_STUBS = r"""
T=$(mktemp -d); mkdir -p "$T/bin" "$T/sudoers.d"
cat > "$T/bin/id" <<'EOF'
#!/bin/bash
[ "$1" = -u ] && [ -z "$2" ] && { echo 0; exit; }
awk -F: -v n="$2" '$1 == n { print $3; f=1 } END { exit !f }' "$T/passwd"
EOF
cat > "$T/bin/getent" <<'EOF'
#!/bin/bash
f="$T/$1"; [ -z "$2" ] && { cat "$f"; exit; }
grep "^$2:" "$f"
EOF
cat > "$T/bin/adduser" <<'EOF'
#!/bin/bash
for n; do :; done
echo "$n:x:1000:1000::/home/$n:/bin/bash" >> "$T/passwd"; echo "adduser $*" >> "$T/log"
EOF
cat > "$T/bin/usermod" <<'EOF'
#!/bin/bash
echo "usermod $*" >> "$T/log"
EOF
cat > "$T/bin/visudo" <<'EOF'
#!/bin/bash
grep -q 'NOPASSWD:ALL$' "$2"
EOF
chmod +x "$T"/bin/*
export T PATH="$T/bin:$PATH" PAD_WSL_CONF="$T/wsl.conf" PAD_SUDOERS_D="$T/sudoers.d"
printf 'root:x:0:0:root:/root:/bin/bash\ngames:x:5:60:games:/usr/games:/usr/sbin/nologin\n' > "$T/passwd"
printf 'adm:x:4:\nsudo:x:27:\ncdrom:x:24:\n' > "$T/group"
printf '[boot]\nsystemd=true\n' > "$T/wsl.conf"
"""


def _run_user_sh(setup, win_user):
    """wsl_default_user.sh under the stubs; *setup* edits $T first.  Fed on
    stdin, like test_shell_script_parses, so any bash on PATH can run it."""
    script = (_USER_STUBS + setup + "\ncat > \"$T/s.sh\" <<'PADEOF'\n"
              + WSL_USER_SH.read_text(encoding="utf-8") + "PADEOF\n"
              + 'bash "$T/s.sh" "%s"; echo "rc=$?"\n' % win_user
              + 'echo "--- conf"; cat "$T/wsl.conf"; echo "--- log"; '
                'cat "$T/log" 2>/dev/null; echo "--- sudoers"; '
                'cat "$T"/sudoers.d/* 2>/dev/null; rm -rf "$T"\n')
    r = subprocess.run(["bash", "-s"], input=script.encode("utf-8"),
                       capture_output=True, timeout=120)
    return (r.stdout.decode("utf-8", "replace")
            + r.stderr.decode("utf-8", "replace"))


@pytest.mark.skipif(not HAS_BASH,
                    reason="no working bash (WSL launcher without a distro?)")
def test_a_root_only_ubuntu_gets_the_user_its_first_boot_would_have_made():
    """★ --no-launch skips Ubuntu's "create a default Unix user" step, and a
    distro with no user logs in as root, where the emulator's window is black
    (PAD-659).  The script makes the user wsl-setup would have: the Windows
    name its way, its groups (only the ones this distro has), sudo, and the
    [user] default=, keeping what wsl.conf already says."""
    out = _run_user_sh("", "David Vanderburgh")
    assert "rc=0" in out, out
    assert "PADUSER=david_vanderburgh 1000" in out, out
    assert "made the user david_vanderburgh" in out, out
    conf = out.split("--- conf")[1].split("--- log")[0]
    assert "[boot]\nsystemd=true" in conf, conf
    assert "[user]\ndefault=david_vanderburgh" in conf, conf
    log = out.split("--- log")[1]
    for g in ("adm", "sudo", "cdrom"):
        assert "usermod -aG %s david_vanderburgh" % g in log, log
    assert "plugdev" not in log, "a group this distro lacks was asked for:\n" + log
    assert "david_vanderburgh ALL=(ALL) NOPASSWD:ALL" in out.split("--- sudoers")[1], out


@pytest.mark.skipif(not HAS_BASH,
                    reason="no working bash (WSL launcher without a distro?)")
def test_a_persons_own_account_is_adopted_never_replaced():
    """A user who already exists is the login, exactly as wsl-setup adopts
    one - no second account, no sudo rule written for somebody else's."""
    out = _run_user_sh(
        "echo 'alice:x:1000:1000::/home/alice:/bin/bash' >> \"$T/passwd\"",
        "david")
    assert "PADUSER=alice 1000" in out and "found the user alice" in out, out
    assert "adduser" not in out.split("--- log")[1], out
    assert "NOPASSWD" not in out.split("--- sudoers")[1], out


@pytest.mark.skipif(not HAS_BASH,
                    reason="no working bash (WSL launcher without a distro?)")
@pytest.mark.parametrize("win_user", ["\u0410\u0434\u043c\u0438\u043d", "games", "1234"],
                         ids=["cyrillic", "system-name", "digits"])
def test_a_windows_name_linux_cannot_use_becomes_pad(win_user):
    """Nothing Linux accepts (Cyrillic, all digits) or a system account's
    name ("games") is not handed to adduser: the user is called pad."""
    out = _run_user_sh("", win_user)
    assert "PADUSER=pad 1000" in out, out


@pytest.mark.skipif(not HAS_BASH,
                    reason="no working bash (WSL launcher without a distro?)")
def test_a_default_somebody_chose_in_wsl_conf_is_left_alone():
    out = _run_user_sh(
        "printf '[user]\\ndefault=bob\\n' >> \"$T/wsl.conf\"", "david")
    conf = out.split("--- conf")[1].split("--- log")[0]
    assert conf.count("default=") == 1 and "default=bob" in conf, conf


def test_the_installer_ships_and_runs_the_user_step():
    iss = ISS.read_text(encoding="utf-8", errors="replace")
    assert re.search(r'Source:\s*"wsl_default_user\.sh"', iss), (
        "wsl_default_user.sh is not installed beside install_prerequisites.ps1")
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    call = ps1.index("if ($wslAvailable -and $ubuntuFound) { Set-WslOrdinaryUser")
    assert call > ps1.index('Write-Step "Checking for an apt-based WSL distro..."'), (
        "the user step runs before the distro has been found")


def test_windows_paths_reach_wslpath_without_a_shell():
    """★ `wsl -- wslpath -a C:\\PAD\\x.sh` hands the line to bash, and wsl.exe
    quotes only an argument with a space in it, so a path without one arrived
    as "C:PADx.sh" (measured on WSL 2.6).  Every wslpath call uses -e."""
    ps1 = PS1.read_text(encoding="utf-8", errors="replace")
    code = [ln for ln in ps1.splitlines() if not ln.lstrip().startswith("#")]
    calls = [ln for ln in code if "wslpath" in ln]
    assert calls, "no wslpath call found"
    for ln in calls:
        assert re.search(r"\s-e\s+wslpath\b", ln), ln


def _run_ordinary_user_step(tmp_path, login, pad_distro=False, manage=True):
    """Set-WslOrdinaryUser against a fake wsl.exe whose default login is
    *login* until --manage (or the restart after the registry write) moves
    it to the user the script reports."""
    ps1 = PS1.read_text(encoding="utf-8")
    block = ps1[ps1.index("function Set-WslOrdinaryUser"):
                ps1.index("# --- Firmware virtualization probe")]
    (tmp_path / "block.ps1").write_text(block, encoding="utf-8")
    (tmp_path / "wsl_default_user.sh").write_text("#!/bin/bash\n")
    fake = tmp_path / "fakewsl"
    fake.mkdir()
    (fake / "login.txt").write_text(login)
    (fake / "fakewsl.py").write_text(
        "import sys, os\n"
        "d = os.path.dirname(os.path.abspath(__file__))\n"
        "st = os.path.join(d, 'login.txt')\n"
        "a = sys.argv[1:]\n"
        "open(os.path.join(d, 'calls.txt'), 'a').write(' '.join(a) + '\\n')\n"
        "if a[:1] == ['--help']:\n"
        "    print(%r)\n"
        "elif a[:1] == ['--manage']:\n"
        "    open(st, 'w').write(a[3])\n"
        "elif a[:1] == ['--terminate']:\n"
        "    p = os.path.join(d, 'pending.txt')\n"
        "    if os.path.exists(p): open(st, 'w').write(open(p).read())\n"
        "elif a[-2:] == ['id', '-un'] and '-u' not in a:\n"
        "    print(open(st).read())\n"
        "elif 'wslpath' in a:\n"
        "    print('/mnt/c/app/wsl_default_user.sh')\n"
        "elif 'bash' in a:\n"
        "    print('made the user david'); print('PADUSER=david 1000')\n"
        "    open(os.path.join(d, 'pending.txt'), 'w').write('david')\n"
        % ("--set-default-user <Username>" if manage else "--list"),
        encoding="utf-8")
    (fake / "wsl.cmd").write_text(
        '@echo off\r\n"%s" "%%~dp0fakewsl.py" %%*\r\n' % sys.executable,
        encoding="ascii")
    # The Unix stub of the same fake, for pwsh on the macOS / Linux runners.
    wsl_sh = fake / "wsl"
    wsl_sh.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n'
                      % (sys.executable, (fake / "fakewsl.py").as_posix()),
                      encoding="ascii")
    try:
        wsl_sh.chmod(0o755)
    except OSError:
        pass
    harness = r"""
$env:PATH = "{fake}" + [IO.Path]::PathSeparator + $env:PATH
function Write-Step($m)      {{ Write-Host "=== $m ===" }}
function Write-Installed($n) {{ Write-Host "INSTALLED: $n" }}
function Write-FAIL($n)      {{ Write-Host "MISSING: $n" }}
function Get-WslDefaultDistro {{ @{{ Name = "Ubuntu-24.04"; Version = 2 }} }}
# The registry fallback writes to a key no test may touch.
function Set-ItemProperty {{ Write-Host "REGISTRY: $args" }}
function Get-ChildItem {{ }}
$script:PadDistro = {pad}
. "{block}"
Set-WslOrdinaryUser
""".format(fake=str(fake).replace("\\", "\\\\"),
           pad='"PAD-Runtime"' if pad_distro else "$null",
           block=str(tmp_path / "block.ps1").replace("\\", "\\\\"))
    hf = tmp_path / "harness.ps1"
    hf.write_text(harness, encoding="utf-8")
    r = subprocess.run([_powershell(), "-NoProfile", "-ExecutionPolicy",
                        "Bypass", "-File", str(hf)],
                       capture_output=True, timeout=180)
    calls = fake / "calls.txt"
    return (r.stdout.decode("utf-8", "replace")
            + r.stderr.decode("utf-8", "replace"),
            calls.read_text() if calls.exists() else "",
            (fake / "login.txt").read_text())


@pytest.mark.skipif(_powershell() is None, reason="no PowerShell")
def test_the_installer_makes_a_root_login_ubuntu_log_in_as_its_user(tmp_path):
    said, calls, login = _run_ordinary_user_step(tmp_path, "root")
    assert "INSTALLED: Ubuntu-24.04 user account 'david'" in said, said + calls
    assert "--manage Ubuntu-24.04 --set-default-user david" in calls, calls
    assert login == "david"
    assert "--terminate" not in calls, (
        "--manage takes effect at once; stopping the distro is not needed:\n"
        + calls)


@pytest.mark.skipif(_powershell() is None, reason="no PowerShell")
def test_an_older_wsl_gets_the_login_through_the_registry(tmp_path):
    """No --set-default-user on this wsl.exe: DefaultUid is written, and the
    distro is stopped so its next start reads it."""
    said, calls, login = _run_ordinary_user_step(tmp_path, "root",
                                                 manage=False)
    assert "--manage" not in calls, calls
    assert "--terminate Ubuntu-24.04" in calls, calls
    assert "INSTALLED: Ubuntu-24.04 user account 'david'" in said, said + calls


@pytest.mark.skipif(_powershell() is None, reason="no PowerShell")
@pytest.mark.parametrize("login,pad", [("alice", False), ("root", True)],
                         ids=["has-a-user", "app-runtime"])
def test_a_distro_that_logs_in_as_somebody_is_not_touched(tmp_path, login, pad):
    said, calls, after = _run_ordinary_user_step(tmp_path, login,
                                                 pad_distro=pad)
    assert "bash" not in calls and "--manage" not in calls, calls
    assert "INSTALLED" not in said and "MISSING" not in said, said
    assert after == login


def test_installers_ship_the_spike3_rig_and_luks_otp():
    """PAD-1090: the Spike 3 rig (tools/spike3_emu) and the LUKS2/OTP code the
    app's Spike 3 decryption loads by path (tools/stern-spike-3/tools/luks_otp.py)
    ship in all three installers; the frozen builds also carry the readers
    the rig's card store loads by path."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    iss = (root / "installer" / "pinball_decryptor.iss").read_text(encoding="utf-8")
    assert r'"{#ProjectDir}\tools\spike3_emu\*"' in iss
    assert r'"{#ProjectDir}\tools\stern-spike-3\tools\luks_otp.py"' in iss
    assert r'"{#ProjectDir}\tools\replay\*"' in iss          # s3run.sh builds the clock from it (PAD-2376)
    for name in ("build_linux.sh", "build_macos.sh"):
        text = (root / "installer" / name).read_text(encoding="utf-8")
        for need in ("tools/spike3_emu:tools/spike3_emu", "tools/replay:tools/replay",
                     "tools/stern-spike-3/tools/luks_otp.py:tools/stern-spike-3/tools",
                     "pinball_decryptor:pinball_decryptor"):
            assert need in text, (name, need)
