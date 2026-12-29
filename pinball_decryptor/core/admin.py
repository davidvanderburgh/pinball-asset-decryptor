"""Administrator-privilege detection.

Direct-SSD mode needs Administrator privileges on Windows because
the raw card handle, ``Set-Disk -IsOffline`` and ``wsl --mount <physical
drive>`` all fail with elevation errors otherwise.

The app starts WITHOUT Administrator on Windows (PAD-1563, GitHub issue
#46); the jobs that need it ask for it as they start.  A Direct-SSD run does
too (PAD-2232): its pipeline runs in the elevated helper
(core/elevated_pipeline.py) while the window stays as it is.  The app used
to restart itself as administrator for it, which WebView2 cannot survive: it
never runs elevated, and its hand-off to an unelevated browser fails with
"Microsoft Edge can't read and write to its data directory".

On macOS / Linux the equivalent operation (``diskutil mount`` /
direct device access for ``debugfs``) usually goes through ``sudo``
when needed (the Docker path) or works at user-level (native
debugfs reading the user's own drive) — so we report "elevated"
when the effective UID is 0 and otherwise let the runtime ``sudo``
prompts handle it.

:func:`resolve_mapped_drive` also lives here because it exists purely
as an elevation side effect: mapped network drives are per logon
session, so paths saved as ``W:\\…`` break the moment the app runs
elevated.
"""

import os
import sys


def is_admin():
    """True if the current process has Administrator / root privileges.

    Wraps the Windows ``IsUserAnAdmin`` and POSIX ``geteuid``.  Errors
    in the Windows path (e.g. missing shell32, sandbox blocking
    ctypes) degrade to ``False`` so the warning banner shows
    conservatively rather than letting a doomed run start.
    """
    if sys.platform == "win32":
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    try:
        import os
        return os.geteuid() == 0
    except (AttributeError, OSError):
        return False


#: Makes Windows PowerShell print UTF-8.  It prints in the console's own code
#: page otherwise, and the umlauts of a German error reached the log broken
#: (PAD-2694).
PS_UTF8 = ("try { [Console]::OutputEncoding = "
           "New-Object System.Text.UTF8Encoding $false } catch {}\n")

#: What :func:`ps_runas` prints when the administrator prompt was not approved.
UAC_DECLINED_MARK = "PAD_UAC_DECLINED"


def ps_runas(command):
    """PowerShell that runs *command* (a ``Start-Process ... -Verb RunAs``) and
    ends with exit code 1 when it fails, having printed
    :data:`UAC_DECLINED_MARK` when the administrator prompt was answered No or
    closed unanswered (Windows closes it after about two minutes), else the
    error itself.

    PowerShell 5.1 keeps only the error's text, in Windows' own language, so
    it is compared with what this Windows says for ERROR_CANCELLED (1223),
    never with English words (PAD-2694)."""
    return PS_UTF8 + (
        "try { " + command + " -ErrorAction Stop } catch {\n"
        "  $no = (New-Object ComponentModel.Win32Exception 1223).Message"
        ".Trim().TrimEnd('.')\n"
        "  if ($_.Exception.Message.Contains($no)) { '"
        + UAC_DECLINED_MARK + "' } else { $_ | Out-String }\n"
        "  exit 1\n"
        "}\n")


def _drive_visible(letter):
    """True if drive *letter* exists in THIS logon session (Windows).

    Uses the GetLogicalDrives bitmask — a pure in-memory lookup, so an
    unreachable NAS behind a mapped letter can't stall the GUI thread the
    way an ``os.path.exists`` probe of the drive root would."""
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        return bool(mask >> (ord(letter.upper()) - ord("A")) & 1)
    except Exception:
        return True     # can't tell — leave the path alone


def _persistent_mapping(letter):
    """The UNC target of the user's persistent drive mapping for *letter*
    (``HKCU\\Network\\<letter>\\RemotePath``), or None."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            "Network\\" + letter.upper()) as k:
            remote, _ = winreg.QueryValueEx(k, "RemotePath")
        return remote or None
    except OSError:
        return None


def resolve_mapped_drive(path):
    """Translate a mapped-network-drive path to its UNC target when the
    drive letter isn't visible in this session (Windows).

    Mapped drive letters are per-logon-session: an elevated ("Run as
    administrator") process runs under a separate token whose session has
    no drive mappings, so a saved ``W:\\mods`` stops resolving under
    elevation even though ``\\\\server\\share`` is reachable (a tester,
    running PAD elevated for flash-image).  The persistent mapping lives
    per-USER in the registry (``HKCU\\Network\\<letter>\\RemotePath``),
    which both sessions share — translate through it.  Anything that
    doesn't fit (non-Windows, no drive letter, letter visible in this
    session, no persistent mapping) returns *path* unchanged."""
    if sys.platform != "win32" or not path:
        return path
    p = path.strip()
    if (len(p) < 2 or p[1] != ":" or not p[0].isalpha()
            or (len(p) > 2 and p[2] not in "\\/")):
        return path
    if _drive_visible(p[0]):
        return path
    remote = _persistent_mapping(p[0])
    if not remote:
        return path
    return remote.rstrip("\\/") + p[2:]
