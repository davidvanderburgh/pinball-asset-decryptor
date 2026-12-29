"""Auto-update checker — checks the GitHub releases API on startup.

Also home to the in-app download flow behind the banner's Install /
Download update button, on the two platforms where fetching the release
asset ourselves beats sending the user to a browser:

Windows
    Downloads ``*_Windows.exe`` and runs it silently.  Files a browser
    saves carry the Mark-of-the-Web, so every release (a brand-new
    unsigned binary with zero reputation) would make the user re-run the
    SmartScreen "Windows protected your PC" gauntlet.  A file the app
    writes has no MOTW, so the whole update is one security prompt: the
    setup exe's own UAC, the app starting unelevated (PAD-1563).

Linux
    Downloads the ``.AppImage`` and offers to start it.  Here the reason
    is simpler: from inside an AppImage, handing a URL to the desktop's
    browser opener is unreliable enough that the Download button did
    nothing at all, with no error, for a tester across four releases.  We
    can always fetch a file; we cannot always open a browser.
"""

import hashlib
import http.client
import json
import os
import subprocess
import sys
import urllib.request

from . import net
from .config import GITHUB_REPO
from . import pad_temp

#: the ⚙ Updates > "Download and install updates in the background" switch
#: (PAD-1024): settings.json key, default and tooltip
AUTO_DOWNLOAD_KEY = "update_auto_download"
AUTO_DOWNLOAD_DEFAULT = True
AUTO_DOWNLOAD_TIP = (
    "When a new version is found, download it and install it beside this "
    "one while you work, so updating is one click on Restart to update and "
    "takes seconds. Off, the update waits for you to press Install update "
    "and downloads and installs then.")

REQUEST_TIMEOUT = 5
# How many releases the update check reads.
#
# GitHub's /releases/latest is "the most recently PUBLISHED release", which
# is not the same thing as "the newest version of the app" — and this repo
# publishes releases that carry no app at all: runtime-N holds the Linux
# image the emulator rigs run on, payloads-N the pinned qemu/hwshim
# binaries.  Both are deliberately separate from the app's own releases
# (they are pinned by SHA-256, so they must not move every time we ship),
# and both took the "latest" slot the moment they were published.
# runtime-1 doing so is why a user on v0.191.0 was told he was up to date
# with v0.192.0 already released: the answer's tag was "runtime-1", which
# parses to no version at all, so the comparison below could never fire.
# Their workflows publish them as PRERELEASES now, which is the only flag
# that keeps a release out of /releases/latest — but that only protects
# copies of the app that are already installed, and nothing stops a future
# non-app release from being published some other way.
#
# So we read a page of releases and pick the newest one whose tag IS a
# version.  The page only has to be deep enough to clear a run of
# asset-holder releases; each row carries its notes and asset list, so
# there is no reason to pull a hundred of them.
RELEASES_PAGE_SIZE = 20
# PAD-1919: when the newest release has no installer for this platform the
# check pages further back for one that does, up to this many pages.  A
# broken Mac build left Mac copies on v1.707.18 while 50+ Windows-only
# releases went out in a day and a half, far past one page.
RELEASES_MAX_PAGES = 5
# PAD-1919: the Mac and Linux installers land 20 to 85 minutes after the
# release is published.  A release still missing this platform's installer
# this long after it went out is not "being published": its build failed,
# and the app says so instead of promising a download for days.
PUBLISH_GRACE_S = 3 * 3600
# Generous cap for the installer download itself — the Windows setup exe
# is a few hundred MB (bundled Python + whisper stack) and GitHub's CDN
# can be slow; this is a per-read timeout, not a whole-download one.
DOWNLOAD_TIMEOUT = 60
_CHUNK = 256 * 1024

# The Windows release asset build.ps1/ISCC produce:
# Pinball_Asset_Decryptor_v{X.Y.Z}_Windows.exe (see pinball_decryptor.iss
# OutputBaseFilename).
_WINDOWS_ASSET_SUFFIX = "_windows.exe"

# Lowercased name suffix of the release asset each platform downloads
# (build_macos.sh names DMGs by arch; PyInstaller can't cross-build, so
# an Apple Silicon user must wait for the AppleSilicon DMG specifically).
_MAC_ARM_SUFFIX = "_macos_applesilicon.dmg"
_MAC_INTEL_SUFFIX = "_macos_intel.dmg"
_LINUX_ASSET_SUFFIX = ".appimage"


def _release_ready(data, platform=None, machine=None):
    """True when the latest release is complete enough to announce to
    *this* platform: it has release notes and the installer asset this
    platform would download.

    The GitHub release row exists the moment the tag + notes are
    published, but CI uploads the installers minutes later (longer when
    an upload fails and needs a re-run) — v0.69.5's banner pointed at a
    release page with no downloads on it.  Each platform gates on its
    own asset because the four installers upload from independent CI
    jobs that finish (or fail) separately.
    """
    if not (data.get("body") or "").strip():
        return False
    plat = platform if platform is not None else sys.platform
    if plat == "win32":
        suffix = _WINDOWS_ASSET_SUFFIX
    elif plat == "darwin":
        import platform as _plat_mod
        mach = (machine if machine is not None
                else _plat_mod.machine()).lower()
        suffix = _MAC_ARM_SUFFIX if mach == "arm64" else _MAC_INTEL_SUFFIX
    else:
        suffix = _LINUX_ASSET_SUFFIX
    return any((asset.get("name") or "").lower().endswith(suffix)
               and asset.get("browser_download_url")
               for asset in data.get("assets") or [])


def _parse_version(version_str):
    v = version_str.strip().lstrip("v")
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return ()


def _latest_version_release(releases):
    """The newest app release in a ``/releases`` page as
    ``(version_tuple, release_dict)``, or None if the page holds no app
    release at all.

    Newest is decided by the PARSED VERSION rather than by the API's own
    ordering (created-at descending, where created-at is the tag's commit
    date), so nothing here depends on when a release row happened to be
    made.

    A tag that doesn't parse as a version is not an app release: that is
    what keeps the runtime-N / payloads-N asset holders out of the update
    check.  Drafts and prereleases are skipped explicitly because
    ``/releases`` lists both and ``/releases/latest`` did not — dropping
    them silently was part of what we're replacing.
    """
    best = None
    for data in releases:
        if not isinstance(data, dict):
            continue
        if data.get("draft") or data.get("prerelease"):
            continue
        version = _parse_version(data.get("tag_name") or "")
        if version and (best is None or version > best[0]):
            best = (version, data)
    return best


def _pick_installer_asset(assets, platform=None, machine=None):
    """The release asset the app can fetch for the running platform, or None.

    Returns ``{"name", "url", "size", "sha256", "kind"}`` — ``sha256``
    comes from the GitHub asset ``digest`` field ("sha256:<hex>", present
    on newer uploads) and is ``None`` when the API doesn't provide one.

    ``kind`` says what the caller may then DO with the file, and the two
    are not the same thing:

    ``windows-installer``
        The Inno setup exe, run silently over the top (see
        :func:`launch_installer_windows`).

    ``appimage``
        The Linux AppImage.  There is nothing to install — the file *is*
        the app — so the caller saves it and offers to start it.  Linux
        is here at all because the browser-download flow it used to have
        was not a flow: inside an AppImage the desktop's URL opener
        inherits a bundle environment it can't run in, and the banner's
        Download button did nothing at all, silently, for a tester across
        v0.85 through v0.88.  Fetching the file ourselves needs no
        browser, so there is nothing left to fail.  A copy running from an
        AppImage makes the new one from its own and the parts that changed
        (PAD-2652); the whole download is what it falls back to.

    ``macos-dmg``
        The disk image.  Mounted, the bundle inside it copied over the
        installed one, and the app relaunched — see
        :func:`install_update_macos`.  Only when the new bundle could not be
        made from the installed one and the parts that changed (PAD-2652).

        THIS USED TO RETURN ``None``, on the reasoning that macOS ``open``
        works fine from a bundle and "a .dmg still has to be mounted and
        dragged by hand, so downloading it for the user saves nothing".
        The second half is what was wrong, and it is the same point the
        Windows path is built on: ``com.apple.quarantine`` is applied by
        the DOWNLOADING application.  A browser sets it, ``urlopen`` does
        not.  So the browser handoff is precisely what produces "can't be
        opened because Apple cannot check it", the trip to Privacy &
        Security and the password — every release, forever.  Fetching the
        file ourselves removes the flag's cause rather than working around
        its effect, exactly as self-downloading dodges SmartScreen on
        Windows.  Mounting the image is a two-line job the app can do.
    """
    plat = platform if platform is not None else sys.platform
    if plat == "win32":
        suffix, kind = _WINDOWS_ASSET_SUFFIX, "windows-installer"
    elif plat.startswith("linux"):
        suffix, kind = _LINUX_ASSET_SUFFIX, "appimage"
    elif plat == "darwin":
        import platform as _plat_mod
        mach = (machine if machine is not None
                else _plat_mod.machine()).lower()
        suffix = _MAC_ARM_SUFFIX if mach == "arm64" else _MAC_INTEL_SUFFIX
        kind = "macos-dmg"
    else:
        return None
    matches = [a for a in assets or []
               if a.get("browser_download_url")
               and (a.get("name") or "").lower().endswith(suffix)]
    if not matches:
        return None
    asset = matches[0]
    if kind == "appimage":
        # CI names AppImages per arch (..._Linux_x86_64.AppImage). Only
        # x86_64 is built today, but an aarch64 user must never be handed
        # an x86_64 image just because it sorted first.
        import platform as _plat_mod
        mach = (machine if machine is not None
                else _plat_mod.machine()).lower()
        arch_matches = [a for a in matches
                        if mach and mach in (a.get("name") or "").lower()]
        if not arch_matches:
            return None
        asset = arch_matches[0]
    digest = asset.get("digest") or ""
    sha256 = (digest[len("sha256:"):]
              if digest.startswith("sha256:") else None)
    picked = {"name": asset["name"], "url": asset["browser_download_url"],
              "size": asset.get("size") or 0, "sha256": sha256, "kind": kind}
    # PAD-1519, PAD-2652: the release's file list, when it publishes one - this
    # copy then updates from what changed alone (core/update_delta.py on
    # Windows, core/update_delta_bundle.py elsewhere) and never downloads the
    # file above
    from .update_delta import pick_manifest_asset
    picked["delta"] = pick_manifest_asset(assets, asset["name"])
    return picked


def check_for_update(current_version, repo=None, not_ready_cb=None,
                     no_installer_cb=None, now=None):
    """Return (latest_version, download_url, notes, installer) if newer,
    else None.

    ``installer`` is :func:`_pick_installer_asset`'s dict when the app
    can fetch this platform's release asset itself, else ``None`` (the
    GUI then falls back to the plain open-in-browser Download button).

    Reads the release LIST and picks the newest version-tagged release
    from it (:func:`_latest_version_release`).  It used to ask GitHub for
    ``/releases/latest``, which answers with the most recently published
    release whatever it is — so the runtime-1 image release shadowed
    v0.192.0 and every installed copy went quiet.

    A newer release whose installers haven't finished uploading (see
    :func:`_release_ready`) is treated as "no update yet" — the banner
    must never point at a download that isn't there.  ``not_ready_cb``,
    when given, is called with the withheld version string so the app
    can log/say "publishing now" instead of a false "up to date".

    ``no_installer_cb`` is called instead of ``not_ready_cb`` when that
    release went out more than :data:`PUBLISH_GRACE_S` ago and still has no
    installer for this platform (its build failed): the app then says so
    rather than "being published", and does not wait for it (PAD-1919).
    ``now`` (epoch seconds) is for tests.

    Raises on network/API failure (URLError, timeout, bad JSON) so the
    caller can tell "couldn't check" apart from "checked, no newer
    version" — the app logs the two outcomes differently.
    """
    target_repo = repo or GITHUB_REPO
    payload = _fetch_release_page(target_repo, 1)

    newest = _latest_version_release(payload)
    if newest is None:
        return None
    latest, release = newest

    tag = release.get("tag_name", "")
    html_url = release.get("html_url", "")
    if not tag or not html_url:
        return None

    current = _parse_version(current_version)
    if current and latest > current:
        if not _release_ready(release):
            if _publish_overdue(release, now):
                if no_installer_cb:
                    no_installer_cb(tag.lstrip("v"))
            elif not_ready_cb:
                not_ready_cb(tag.lstrip("v"))
            # PAD-1697: the Mac and Linux installers upload from their own
            # CI jobs, 20 to 85 minutes after Windows', and on a day of
            # releases every few minutes the newest one is ALWAYS still
            # uploading for a Mac - a v1.625.1 user sat on "v1.669.2 is
            # being published" while v1.669.1's DMG had been up for half an
            # hour.  So offer the newest release that IS ready and still
            # newer than this copy; the not-ready one stays named above,
            # and the app moves on to it once its download is up.
            release = _newest_ready_release(payload, current, latest)
            page = 1
            # PAD-1919: nothing ready on this page - look further back,
            # until a page reaches this copy's own version.
            while (release is None and page < RELEASES_MAX_PAGES
                   and len(payload) >= RELEASES_PAGE_SIZE * page
                   and not _reaches(payload, current)):
                page += 1
                more = _fetch_release_page(target_repo, page)
                if not more:
                    break
                payload = payload + more
                release = _newest_ready_release(payload, current, latest)
            if release is None:
                return None
            tag = release.get("tag_name", "")
            html_url = release.get("html_url", "")
            if not tag or not html_url:
                return None
        return (tag.lstrip("v"), html_url, release.get("body", "") or "",
                _pick_installer_asset(release.get("assets")))
    return None


def _fetch_release_page(target_repo, page):
    """One page of the repo's release list (a list), raising on anything
    else."""
    url = (f"https://api.github.com/repos/{target_repo}/releases"
           f"?per_page={RELEASES_PAGE_SIZE}")
    if page > 1:
        url += f"&page={page}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Pinball-Asset-Decryptor-UpdateCheck",
        },
    )
    # net.urlopen, not a bare urlopen: the frozen macOS app has no
    # OpenSSL default CA path, so the default context can't verify
    # api.github.com and every check fails (see core/net.py).
    with net.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode())
    if not isinstance(payload, list):
        # Anything but a list means we didn't get the release feed (an API
        # message body, say).  Raise rather than return None: the caller
        # then reports "couldn't check", which is true, where "no update"
        # would be exactly the false reassurance this function is here to
        # stop giving.
        raise ValueError("unexpected release feed from GitHub: %s"
                         % str(payload)[:200])
    return payload


def _reaches(releases, current):
    """True when *releases* already holds a version at or below *current*
    (older pages can only hold older ones)."""
    for data in releases:
        if isinstance(data, dict):
            version = _parse_version(data.get("tag_name") or "")
            if version and version <= current:
                return True
    return False


def _publish_overdue(release, now=None):
    """True when *release* was published more than PUBLISH_GRACE_S ago."""
    import datetime
    stamp = release.get("published_at") or ""
    try:
        published = datetime.datetime.strptime(
            stamp, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return False
    if now is None:
        import time
        now = time.time()
    return now - published > PUBLISH_GRACE_S


def _newest_ready_release(releases, current, below):
    """The newest app release in *releases* newer than *current*, older
    than *below*, whose installer for this platform is up, or None."""
    best = None
    for data in releases:
        if not isinstance(data, dict):
            continue
        if data.get("draft") or data.get("prerelease"):
            continue
        version = _parse_version(data.get("tag_name") or "")
        if (version and current < version < below
                and (best is None or version > best[0])
                and _release_ready(data)):
            best = (version, data)
    return best[1] if best else None


def download_installer(url, dest_path, *, expected_sha256=None,
                       expected_size=None, progress_cb=None, cancel_cb=None,
                       opener=None):
    """Stream the installer to ``dest_path``; return the total bytes read.

    ``progress_cb(bytes_done)`` fires per chunk; ``cancel_cb()`` truthy
    aborts.  A cancelled, short, or digest-mismatched download deletes
    the partial file and raises — never leave a half-written exe where
    the caller might run it.

    The bytes go to ``<dest>.part`` and are renamed into place only once the
    whole file is in and verified (PAD-1024).  The background download can
    be cut off by the app closing, which kills its thread with no exception
    to clean up after, and a file under the final name is what
    :func:`staged_update_ok` would otherwise be asked to vouch for next run.

    PAD-1733: a connection that drops part way RESUMES with a range request
    from the byte it stopped at.  http.client answers a connection closed
    before its Content-Length with an empty read, not an error, so a cut-off
    download used to look finished and fail only the hash check ("installer
    download failed integrity check") - every time, for a user whose line
    drops a 165 MB download now and then.  ``expected_size`` (the size the
    release publishes) or else the answer's Content-Length says how much is
    due; an attempt that gets some bytes and then stops (an empty read, a
    reset, a timeout) is resumed, up to :data:`DOWNLOAD_TRIES` requests in
    all.  An attempt that gets nothing raises as before.
    """
    do_open = opener or net.urlopen
    digest = hashlib.sha256()
    done = 0
    total = int(expected_size or 0) or None
    part = str(dest_path) + PART_SUFFIX
    try:
        with open(part, "wb") as out:
            for attempt in range(1, DOWNLOAD_TRIES + 1):
                headers = {"User-Agent": "Pinball-Asset-Decryptor-UpdateCheck"}
                if done:
                    headers["Range"] = "bytes=%d-" % done
                req = urllib.request.Request(url, headers=headers)
                got = 0
                try:
                    with do_open(req, timeout=DOWNLOAD_TIMEOUT) as resp:
                        status = getattr(resp, "status", None)
                        if done and status != 206:
                            # the server ignored the range: this answer is
                            # the whole file from byte 0, so start over
                            out.seek(0)
                            out.truncate()
                            digest = hashlib.sha256()
                            done = 0
                        if total is None and not done:
                            total = _content_length(resp)
                        while True:
                            if cancel_cb and cancel_cb():
                                raise InterruptedError("download canceled")
                            chunk = resp.read(_CHUNK)
                            if not chunk:
                                break
                            out.write(chunk)
                            digest.update(chunk)
                            done += len(chunk)
                            got += len(chunk)
                            if progress_cb:
                                progress_cb(done)
                except InterruptedError:
                    raise
                except (OSError, http.client.HTTPException):
                    # a reset or timeout mid-stream: resume what came in;
                    # one that brought nothing is a real failure
                    if not got:
                        raise
                if total is None or done >= total:
                    break
                if not got:
                    break                  # nothing came: stop asking
            if total is not None and done < total:
                raise EOFError(
                    "the download ended early (%d of %d bytes, %d tries) - "
                    "the connection keeps dropping" % (done, total, attempt))
            if total is not None and done > total:
                raise ValueError("the download is bigger than published "
                                 "(%d of %d bytes)" % (done, total))
        if expected_sha256 and digest.hexdigest() != expected_sha256:
            raise ValueError(
                "installer download failed integrity check "
                f"(sha256 {digest.hexdigest()[:12]}… != published "
                f"{expected_sha256[:12]}…)")
        os.replace(part, dest_path)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
    return done


def _content_length(resp):
    """The answer's Content-Length as an int, or None."""
    try:
        value = resp.headers.get("Content-Length")
    except AttributeError:
        return None
    try:
        return int(value) if value else None
    except ValueError:
        return None


#: requests one installer download may take, resuming after each drop
#: (PAD-1733)
DOWNLOAD_TRIES = 20


#: what :func:`download_installer` writes to until the file is whole
PART_SUFFIX = ".part"


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def staged_update_ok(path, installer, check_digest=True):
    """True when *path* is a whole copy of *installer*'s release asset.

    PAD-1024: the background download leaves the update on disk for a later
    "Restart to update", possibly in a later run of the app (the user quit
    instead).  The file is reused only when it is the size GitHub publishes
    and, with ``check_digest``, hashes to the published SHA-256 - a few
    seconds for the setup exe, which the background thread spends rather
    than the click.  No published size or digest is not a reason to refuse
    a file that is there; the download itself verified it when it could.
    """
    try:
        if not os.path.isfile(path):
            return False
        size = int((installer or {}).get("size") or 0)
        if size and os.path.getsize(path) != size:
            return False
        want = (installer or {}).get("sha256")
        if check_digest and want and _file_sha256(path) != want:
            return False
    except (OSError, ValueError):
        return False
    return True


# Inno Setup switches for the unattended install-over-the-top:
#   /VERYSILENT               no wizard and no progress window either
#                             (PAD-1529, David: "why am i suddenly seeing
#                             the setup window").  The update splash
#                             (core/update_splash) is what the user watches
#                             from the click to the new version's window; a
#                             Setup window on top of it read as something
#                             having gone wrong.  Not /SUPPRESSMSGBOXES: an
#                             install that cannot go on still says so
#   /NORESTART                never reboot out from under the user
#   /FORCECLOSEAPPLICATIONS   let Setup close our python process if it's
#                             somehow still holding files when the copy
#                             starts (we exit right after launching, but
#                             this makes the race harmless)
#   /RELAUNCH=1               custom flag the .iss reads to reopen the
#                             app when the silent install finishes
#   /MERGETASKS="!runprereqs" Inno remembers task selections per AppId,
#                             so a user who ticked "Install prerequisites"
#                             on their first install would silently re-run
#                             the whole WSL2/partclone/gpg pass on every
#                             in-app update.  Force it off here (the app
#                             probes prereqs at runtime and offers
#                             "Install Missing" if any are actually gone);
#                             MERGETASKS keeps the user's other remembered
#                             choices (e.g. desktop icon) intact.
INSTALLER_ARGS = ('/VERYSILENT /NORESTART /FORCECLOSEAPPLICATIONS /RELAUNCH=1 '
                  '/MERGETASKS="!runprereqs"')


def installer_args(elevated=None):
    """:data:`INSTALLER_ARGS`, plus ``/NOREDIRECTIONGUARD`` when this
    process is already elevated (PAD-1635).

    Inno Setup 6.7+ turns on Windows' RedirectionGuard for Setup.  Since
    6.7.4 the app it relaunches as the original user does not inherit it -
    but a Setup started by an ELEVATED app has no original user to drop to,
    so the relaunched app still inherits it, and then opens no folder
    reached through a junction a non-admin made (WinError 448).  Only that
    case turns the guard off; an unelevated app's update keeps it."""
    if elevated is None:
        from .admin import is_admin
        elevated = is_admin()
    return INSTALLER_ARGS + (" /NOREDIRECTIONGUARD" if elevated else "")


def launch_installer_windows(path, shell_execute=None, elevated=None):
    """Run the downloaded setup exe unattended; True on successful launch.

    Uses ShellExecuteW so the exe's requireAdministrator manifest is
    honoured: the app starts unelevated (PAD-1563), so this raises the
    standard consent dialog once (none in a run that is elevated already).
    """
    if shell_execute is None:
        import ctypes
        shell_execute = ctypes.windll.shell32.ShellExecuteW  # noqa
    ret = shell_execute(None, "open", str(path), installer_args(elevated),
                        None, 1)
    # Per the ShellExecute contract, values > 32 mean success.
    return int(ret) > 32


def _wsl_shutdown():
    """``wsl --shutdown``, bounded.  Its own function so the tests and the
    proof shot can stand in for it without shutting down a real WSL."""
    subprocess.run(["wsl.exe", "--shutdown"], capture_output=True, timeout=60,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def restart_wsl_for_update(platform=None):
    """Shut WSL down as the app closes for an in-app update.  Returns the
    line for the log, or None when there was nothing to say.

    PAD-150.  A tester had to press Restart WSL after EVERY in-app update: the
    emulator's game window came up with no picture, the virtual playfield was
    fine, and a restart (or a reboot) cured it without reopening PAD.  His log
    from the first run after one settled what PAD-146 could not.
    ``[watch] WSL session up 0h 2m`` put the VM's start BEFORE the updated app
    opened, so it was the VM the old app had started and the update carried
    over.  ``[padglhost] picture: FIRST at frame 81`` said the game was
    drawing.  So the picture was lost between WSLg and the Windows desktop, on
    a VM that outlived the app that started it, and restarting that VM is the
    known cure.  Doing it here means the updated app starts a fresh one, which
    is exactly what Restart WSL left him with.

    WHAT IT WILL NOT SHUT DOWN.  ``wsl --shutdown`` stops every distro, so it
    runs only when everything running is ours to stop: PAD-Runtime, or the
    machine's default distro, which is where the app runs without the runtime.
    Anything else running (Docker Desktop's distro, a second Linux) leaves WSL
    alone and the line says how to do it by hand.  Nothing running means
    nothing to restart, and no line.

    The caller runs this after the emulators are taken down: they stop through
    wsl.exe, and a stop after this would boot the VM again.
    """
    if (platform or sys.platform) != "win32":
        return None
    from . import runtime, wsl_disk
    running = wsl_disk.running_distros()
    if not running:
        return None
    ours = {runtime.DISTRO.casefold()}
    default = wsl_disk.default_distro_name()
    if default:
        ours.add(default.casefold())
    # Only the Stern Emulate tabs (and VPX) have Restart WSL…; this note
    # covers every emulator, so it names the button by where it is (PAD-1966).
    by_hand = ("If an emulator's game window has no picture after the "
               "update, restart WSL: the Stern Emulate tab's Restart WSL… "
               "button does it, and so does restarting Windows.")
    others = [n for n in running if n.casefold() not in ours]
    if others:
        return ("Left WSL running for the update, because %s %s running in "
                "it too. %s" % (", ".join(others),
                                "is" if len(others) == 1 else "are", by_hand))
    try:
        _wsl_shutdown()
    except Exception as exc:                            # noqa: BLE001
        return "Couldn't shut WSL down for the update (%s). %s" % (exc,
                                                                   by_hand)
    return ("Shut WSL down for the update, so the emulator's game window "
            "starts fresh afterwards. WSL starts again by itself when the "
            "app needs it.")


def macos_app_bundle(start=None):
    """The ``.app`` this process is running from, or None.

    Walks up from the executable rather than guessing ``/Applications``: the
    user may have put the bundle anywhere, and replacing the wrong copy is a
    far worse outcome than declining to update.
    """
    p = os.path.abspath(start or sys.executable)
    while True:
        if p.endswith(".app"):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


#: Swaps the bundle once this process has exited, then starts the new one.
#: A SEPARATE PROCESS is not a style choice: a running app cannot delete the
#: bundle it is executing from, so something has to outlive it.  `kill -0`
#: polls for the pid rather than sleeping a guessed interval; the script
#: removes itself last so nothing is left in the temp directory.
_MAC_SWAP_SCRIPT = """#!/bin/sh
while kill -0 %(pid)d 2>/dev/null; do sleep 0.3; done
rm -rf %(old)s.old
mv %(old)s %(old)s.old || exit 1
mv %(new)s %(old)s || { mv %(old)s.old %(old)s; exit 1; }
rm -rf %(old)s.old
open %(old)s
rm -f "$0"
"""


def install_update_macos(dmg_path, bundle=None, run=None, popen=None,
                         pid=None):
    """Replace the running ``.app`` with the one inside *dmg_path*.

    Returns ``(True, "")`` once the swap has been handed to a detached helper,
    or ``(False, reason)`` with nothing changed.

    NO GATEKEEPER PROMPT COMES OUT OF THIS, which is the entire point.  The
    quarantine flag that produces "can't be opened because Apple cannot check
    it for malicious software" is set by whatever downloads a file; the app's
    own ``urlopen`` does not set it, so the bundle copied out of this image
    was never quarantined.  The ``xattr -dr`` below is belt and braces for an
    image that arrived some other way.

    The swap runs after this process exits (see ``_MAC_SWAP_SCRIPT``) and moves
    the old bundle aside before moving the new one in, so a failure at the last
    step puts the working app back rather than leaving no app at all.

    PAD-1024 split it in two, :func:`stage_update_macos` and
    :func:`commit_update_macos`, so the background download can also do the
    copying while the user works and Restart to update is only the swap.
    """
    bundle = bundle or macos_app_bundle()
    ok, staged = stage_update_macos(dmg_path, bundle=bundle, run=run)
    if not ok:
        return False, staged
    return commit_update_macos(staged, bundle=bundle, popen=popen, pid=pid)


def macos_staged_path(bundle):
    """Where :func:`stage_update_macos` puts the new bundle: hidden, beside
    the running one, so the swap is a rename on one volume."""
    return os.path.join(os.path.dirname(bundle),
                        ".%s.new" % os.path.basename(bundle))


def stage_update_macos(dmg_path, bundle=None, run=None):
    """Copy the new ``.app`` out of *dmg_path* to beside the running one,
    unquarantined.  Returns ``(True, staged_path)`` or ``(False, reason)``
    with nothing left behind."""
    import shutil
    import tempfile

    run = run or subprocess.run
    bundle = bundle or macos_app_bundle()
    if not bundle:
        return False, "could not work out which application bundle to replace"
    parent = os.path.dirname(bundle)
    if not os.access(parent, os.W_OK):
        # The one case that genuinely needs a password.  Say so and let the
        # caller fall back to the browser rather than half-doing it.
        return False, "%s is not writable by you" % parent

    mnt = pad_temp.mkdtemp(prefix="pad-update-")
    staged = macos_staged_path(bundle)
    try:
        r = run(["hdiutil", "attach", "-nobrowse", "-readonly",
                 "-mountpoint", mnt, str(dmg_path)],
                capture_output=True, text=True)
        if getattr(r, "returncode", 1) != 0:
            return False, ("could not mount the disk image: %s"
                           % (getattr(r, "stderr", "") or "").strip())
        try:
            apps = sorted(n for n in os.listdir(mnt) if n.endswith(".app"))
            if not apps:
                return False, "the disk image contains no application"
            shutil.rmtree(staged, ignore_errors=True)
            r = run(["ditto", os.path.join(mnt, apps[0]), staged],
                    capture_output=True, text=True)
            if getattr(r, "returncode", 1) != 0:
                shutil.rmtree(staged, ignore_errors=True)
                return False, ("could not copy the new version out of the "
                               "image: %s"
                               % (getattr(r, "stderr", "") or "").strip())
        finally:
            run(["hdiutil", "detach", mnt, "-quiet"],
                capture_output=True, text=True)
    finally:
        shutil.rmtree(mnt, ignore_errors=True)

    run(["xattr", "-dr", "com.apple.quarantine", staged],
        capture_output=True, text=True)
    return True, staged


def macos_signature_error(staged, bundle, run=None):
    """Why macOS would not accept the signature of *staged*, a new bundle
    made from the changed parts (PAD-2652), or None.

    Its files are the released ones byte for byte, so this is a second look.
    It never asks for more than the running *bundle* gives: one that macOS
    does not call valid either says nothing about how *staged* was made."""
    run = run or subprocess.run

    def _error(path):
        try:
            r = run(["codesign", "--verify", "--deep", path],
                    capture_output=True, text=True)
        except OSError as e:
            return str(e)
        if getattr(r, "returncode", 1) == 0:
            return None
        lines = (getattr(r, "stderr", "") or "").strip().splitlines()
        return lines[0] if lines else "codesign says it is not valid"
    err = _error(staged)
    return err if err and _error(bundle) is None else None


def commit_update_macos(staged, bundle=None, popen=None, pid=None):
    """Hand the swap of *staged* for the running bundle to a helper that
    runs once this process has exited.  Returns ``(True, "")`` or
    ``(False, reason)``."""
    import stat
    import tempfile

    popen = popen or subprocess.Popen
    bundle = bundle or macos_app_bundle()
    if not bundle:
        return False, "could not work out which application bundle to replace"
    if not os.path.isdir(staged):
        return False, "the new version is no longer where it was copied to"
    fd, script = tempfile.mkstemp(prefix="pad-swap-", suffix=".sh")
    with os.fdopen(fd, "w", newline="\n") as f:
        f.write(_MAC_SWAP_SCRIPT % {
            "pid": pid if pid is not None else os.getpid(),
            "old": _shquote(bundle), "new": _shquote(staged)})
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    popen(["/bin/sh", script], start_new_session=True)
    return True, ""


def _shquote(path):
    """Single-quote *path* for /bin/sh — bundle paths contain spaces."""
    return "'" + str(path).replace("'", "'\\''") + "'"
