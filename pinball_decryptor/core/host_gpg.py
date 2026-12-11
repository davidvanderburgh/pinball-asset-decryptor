"""Find the host's gpg, with nothing but the standard library.

Spooky's gpg.py and the prerequisite check both look gpg up here.  It is its
own leaf module because the macOS Multi-boot container imports Spooky's
GPG layer from a bare stdlib python3 with only a few staged files
(multiboot_docker._PACKAGE_FILES); prereqs.py, which pulls in the WSL
runtime, cannot go there (PAD-2033).
"""

import os
import shutil
import sys
from typing import Optional


#: Where Homebrew (Apple Silicon, Intel), MacGPG and MacPorts put their
#: binaries.  A GUI app on a Mac inherits launchd's PATH, which has none of
#: them, so a host probe that only looked at PATH would call an installed
#: gpg missing.  The same list bof/executor.py's MacExecutor prepends.
MAC_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin",
                 "/usr/local/MacGPG2/bin", "/opt/local/bin")


def _host_path() -> Optional[str]:
    """The PATH a host probe looks along: on a Mac, the tool folders above
    ahead of the inherited PATH; elsewhere None (= the process PATH)."""
    if sys.platform != "darwin":
        return None
    return os.pathsep.join(MAC_TOOL_DIRS + (os.environ.get("PATH", ""),))


def _windows_saved_path() -> str:
    """Read the machine and user PATH as configured for new Windows processes."""
    import winreg

    paths = []
    for hive, key in (
        (winreg.HKEY_LOCAL_MACHINE,
         r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, "Environment"),
    ):
        try:
            with winreg.OpenKey(hive, key) as env:
                path, kind = winreg.QueryValueEx(env, "Path")
            if kind == winreg.REG_EXPAND_SZ:
                path = winreg.ExpandEnvironmentStrings(path)
            if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and path:
                paths.append(path)
        except OSError:
            continue
    return os.pathsep.join(paths)


def find_host_gpg() -> Optional[str]:
    """Find the GPG executable used by Spooky's prerequisite and operations."""
    if sys.platform != "win32":
        return shutil.which("gpg", path=_host_path())

    # Prefer native GnuPG over Git for Windows' MSYS gpg, which can
    # misinterpret the Windows paths we pass to it (PAD-1418).
    for folder in (
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("ProgramW6432", r"C:\Program Files"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs"),
    ):
        candidate = os.path.join(folder, "GnuPG", "bin", "gpg.exe")
        if os.path.isabs(candidate) and os.path.isfile(candidate):
            return candidate

    found = shutil.which("gpg.exe")
    if found:
        return os.path.abspath(found)

    # A running PAD instance can outlive an installer updating PATH.
    path = _windows_saved_path()
    found = shutil.which("gpg.exe", path=path) if path else None
    return os.path.abspath(found) if found else None
