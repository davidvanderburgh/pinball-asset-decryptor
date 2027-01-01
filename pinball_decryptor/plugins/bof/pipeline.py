"""Decrypt and modify pipelines for BOF Asset Decryptor."""

import os
import re
import shlex
import shutil
import struct
import sys
import tempfile
import threading
import time
import zipfile

from ...core import pad_temp, space_keeper
from ...core.checksums import generate_checksums, modified_files
from ...core.extract_feed import HasFeed
from ...core.progress_plan import WRITE_STEPS, PlannedRun
from .games import (
    GAME_DB, FUN_FILE_TO_GAME, DECRYPT_PHASES, MODIFY_PHASES,
    GPG_DECRYPT_TIMEOUT, TAR_EXTRACT_TIMEOUT, GDRE_TIMEOUT,
    CHECKSUM_TIMEOUT, TAR_PACK_TIMEOUT,
)
from .executor import CommandError

# Temp names under /var/tmp carry this process's id: two runs of the same
# title (two app windows, or two sessions) must never share one, or both
# decrypt into the same file at once.  The bof_ prefix is what
# core.wsl_disk clears stale ones by.
_RUN = os.getpid()

CHECKSUMS_FILE = ".checksums.md5"

# BOF's newer Godot builds (May 2026 onward) rename the embedded PCK magic
# from the stock "GDPC" to "GBOF" — likely to defeat off-the-shelf tools
# like GDRE.  The PCK format is otherwise identical, so a 4-byte swap at the
# header and trailer offsets is enough to make tools recognise it again.
# DecryptPipeline patches the output binary (so the user / GDRE can browse
# the PCK); ModifyPipeline patches the in-flight temp binary before calling
# GDRE and then swaps the new binary back to GBOF before re-packaging so the
# game still loads its PCK on the real machine.
_BOF_PCK_MAGIC = b"GBOF"
_GODOT_PCK_MAGIC = b"GDPC"

# Inline python3 script executed via the shell to swap the 4-byte PCK magic
# at both occurrences (PCK header + trailer) in an embedded-PCK Godot binary.
# Returns one of:  "patched:..." | "skip:..." | "error:..."
_PATCH_MAGIC_SCRIPT = r"""
import os, struct, sys
path, from_m, to_m = sys.argv[1], sys.argv[2].encode(), sys.argv[3].encode()
size = os.path.getsize(path)
if size < 12:
    print("skip:too_small"); sys.exit(0)
with open(path, "r+b") as f:
    f.seek(size - 4); trailer = f.read(4)
    if trailer == to_m:
        print("skip:already_" + to_m.decode()); sys.exit(0)
    if trailer != from_m:
        print("skip:trailer=" + repr(trailer)); sys.exit(0)
    f.seek(size - 12); pck_size = struct.unpack("<Q", f.read(8))[0]
    header_off = size - 12 - pck_size
    if header_off < 0 or header_off >= size - 12:
        print("skip:bad_offset=" + str(header_off)); sys.exit(0)
    f.seek(header_off); header = f.read(4)
    if header != from_m:
        print("skip:header=" + repr(header)); sys.exit(0)
    f.seek(header_off); f.write(to_m)
    f.seek(size - 4); f.write(to_m)
print("patched:offset=" + str(header_off) + ",size=" + str(pck_size))
"""


def _patch_pck_magic(executor, exec_path, from_magic, to_magic, log_cb=None):
    """Swap the Godot PCK magic in *exec_path* (a path on the executor's
    filesystem) from *from_magic* to *to_magic*.  Both magics must be exactly
    4 printable ASCII bytes.

    Returns the raw status string from the helper script (caller may inspect
    or log).  Never raises — the patch is best-effort; if the binary doesn't
    have an embedded PCK or the magic doesn't match, this no-ops.
    """
    import base64 as _b64
    assert len(from_magic) == 4 and len(to_magic) == 4
    script_b64 = _b64.b64encode(_PATCH_MAGIC_SCRIPT.encode()).decode()
    from_s = from_magic.decode()
    to_s = to_magic.decode()
    try:
        out = executor.run(
            f"echo {script_b64!r} | base64 -d | "
            f"python3 - {exec_path!r} {from_s!r} {to_s!r} 2>&1",
            timeout=120,
        ).strip()
    except Exception as e:
        out = f"error:{e}"
    if log_cb:
        if out.startswith("patched"):
            log_cb(f"  Patched PCK magic {from_s} -> {to_s} ({out})", "info")
        elif out.startswith("skip:already_"):
            log_cb(f"  PCK magic already {to_s}, no patch needed.", "info")
        elif out.startswith("skip"):
            log_cb(f"  Skipped PCK magic patch: {out}", "info")
        else:
            log_cb(f"  PCK magic patch failed: {out}", "warning")
    return out


def _parse_import_remap(import_file_path):
    """Parse a Godot .import file and return the dest path (relative to pck root).

    Returns None if the file doesn't exist or has no remap path.
    """
    if not os.path.isfile(import_file_path):
        return None
    try:
        with open(import_file_path, "r") as f:
            for line in f:
                line = line.strip()
                if line.startswith("path="):
                    path = line.split("=", 1)[1].strip('"').strip("'")
                    if path.startswith("res://"):
                        path = path[len("res://"):]
                    return path
    except Exception:
        pass
    return None


def _wsl_tmp(game_key, suffix):
    """A /var/tmp staging path of this run's own: two runs on one game (two
    sessions, or the app and a test) shared one name, and the second gpg
    overwrote the first's tarball under it (PAD-2124)."""
    import uuid
    return "/var/tmp/bof_%s_%d_%s%s" % (game_key, os.getpid(), uuid.uuid4().hex[:8], suffix)


#: The update packed in one pass (PAD-2730): tar, the gzip and gpg run at the
#: same time, with no packed file in between.  gpg does not compress again
#: what is already packed.  dd writes the file: gpg's own small blocks crawl on
#: a Windows drive, and its two sizes make it gather full blocks on a Mac too.
#: The pipe is a process group of its own (``set -m``), so stopping it leaves
#: nothing running; this shell stops it by itself when the app has gone.  The
#: old update is only replaced by a finished one.
_PACK_SCRIPT = r"""
export LC_ALL=C
job=@JOB@; out=@OUT@
bad() { echo "$1" >> "$job/bad"; exit 1; }
zip=gzip; command -v pigz >/dev/null 2>&1 && zip=pigz
set -m
(
  set -o pipefail
  cd @TREE@ || exit 1
  {
    { tar -cf - * 2>"$job/tar" || bad tar; } | { $zip 2>"$job/gzip" || bad gzip; } &&
    { [ -z @TAIL@ ] || cat @TAIL@ 2>"$job/project" || bad project; }
  } | { @GPG@ --batch --yes --passphrase=@PASS@ --symmetric --cipher-algo AES256 --compress-algo none \
        --output - 2>"$job/gpg" || bad gpg; } |
  { dd ibs=65536 obs=8388608 of="$out" 2>"$job/disk" || bad disk; }
) </dev/null &
pipe=$!
end() { kill -TERM -- "-$pipe" 2>/dev/null; rm -f "$out"; exit 1; }
trap '' PIPE
trap end HUP INT TERM
echo "kill -TERM -- -$pipe" > "$job/stop"
# nobody left to read this (the app or its WSL window is gone): stop
while kill -0 "$pipe" 2>/dev/null; do
  size=$(stat -c%s "$out" 2>/dev/null || stat -f%z "$out" 2>/dev/null || echo 0)
  echo "SIZE $size" 2>/dev/null && kill -0 "$PPID" 2>/dev/null || end
  sleep 0.5
done
wait "$pipe"; rc=$?
[ -s "$job/bad" ] && rc=1
if [ "$rc" = 0 ]; then
  mv -f "$out" @FINAL@ 2>"$job/move" && exit 0
  echo move > "$job/bad"
fi
rm -f "$out"
# a step that fails takes the ones before it down with it: the last one in
# the line is the cause
for step in move disk gpg project gzip tar; do
  if grep -qx "$step" "$job/bad" 2>/dev/null; then
    echo "FAILED $step"; tail -n 20 "$job/$step"; exit 1
  fi
done
echo "FAILED unknown"; exit 1
"""

_PACK_FAILED = {
    "tar": "Packing the game failed",
    "gzip": "Compressing the game failed",
    "project": "Putting the project in the update failed",
    "gpg": "GPG encryption failed",
    "disk": "The update could not be written",
    "move": "The finished update could not be put in place of the old one",
}


class _nullctx:
    """No-op context manager."""
    def __enter__(self): return self
    def __exit__(self, *exc): pass


class PipelineError(Exception):
    def __init__(self, phase, message):
        self.phase = phase
        self.message = message
        super().__init__(message)


class _BasePipeline(PlannedRun, HasFeed):
    def __init__(self, log_cb, phase_cb, progress_cb, done_cb):
        self._log = log_cb
        self._phase_cb = phase_cb
        self._progress = progress_cb
        self._done = done_cb
        self._cancelled = False
        self.log_link = None  # optional: fn(text, url)
        # Active progress "band" — a [lo, hi] sub-range of 0..100 that
        # phase-local progress is mapped into, so the multi-phase Write
        # drives ONE monotonic 0→100 bar instead of resetting each phase.
        self._band = (0.0, 100.0)

    def cancel(self):
        self._cancelled = True

    def _check_cancel(self):
        if self._cancelled:
            raise PipelineError("Canceled", "Operation canceled by user.")

    def _set_phase(self, index):
        self._phase_cb(index)

    def _set_band(self, lo, hi):
        """Set the global progress band subsequent ``_bp`` calls map into."""
        self._band = (float(lo), float(hi))

    def _bp(self, cur, total, desc=""):
        """Banded progress: map a phase-local ``(cur, total)`` into the
        active band and emit a global 0..100 value.  ``total<=0`` reports
        the band floor (a definite value, NOT indeterminate) so the bar
        never flips animation styles or resets mid-run."""
        lo, hi = self._band
        frac = (min(max(cur, 0), total) / total) if total and total > 0 else 0.0
        self._progress(int(round(lo + (hi - lo) * frac)), 100, desc)

    def _poll_file_progress(self, wsl_path, expected_bytes, label=""):
        """Return a context manager that polls a WSL file's size in a
        background thread and updates the progress bar as a percentage
        of *expected_bytes*.  Stops automatically on ``__exit__``."""
        parent = self
        stop = threading.Event()

        def _poll():
            while not stop.is_set():
                try:
                    out = parent.executor.run(
                        f"stat -f%z {wsl_path!r} 2>/dev/null || stat -c%s {wsl_path!r} 2>/dev/null || echo 0",
                        timeout=5,
                    ).strip()
                    cur = int(out)
                except Exception:
                    cur = 0
                if expected_bytes > 0:
                    pct = min(cur, expected_bytes)  # clamp; banded below
                    label_pct = min(int(100 * cur / expected_bytes), 99)
                    parent._bp(pct, expected_bytes,
                               f"{label} {label_pct}%" if label else f"{label_pct}%")
                stop.wait(1.0)

        class _Ctx:
            def __enter__(self_ctx):
                self_ctx._t = threading.Thread(target=_poll, daemon=True)
                self_ctx._t.start()
                return self_ctx
            def __exit__(self_ctx, *exc):
                stop.set()
                self_ctx._t.join(timeout=3)

        return _Ctx()

    def _resolve_gpg(self):
        """Full path to gpg (found even from a macOS .app bundle), or None
        when there is no gpg where this plugin runs.

        None used to be spelled "gpg" as a last resort, which sent a Mac
        without GnuPG into the decrypt anyway and out of it with "bash: gpg:
        command not found" under a "check that the .fun file is not
        corrupted" hint (PAD-220); the callers now stop first and say what
        is missing (:func:`missing_gpg_text`).
        """
        # 1. On macOS/Linux: check common paths directly from Python (no bash)
        if sys.platform != "win32":
            for candidate in [
                "/opt/homebrew/bin/gpg",
                "/usr/local/bin/gpg",
                "/usr/local/MacGPG2/bin/gpg",
                "/opt/local/bin/gpg",
                "/usr/bin/gpg",
            ]:
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    return candidate

        # 2. Ask the executor (goes through bash/WSL)
        try:
            path = self.executor.run(
                "command -v gpg 2>/dev/null || which gpg 2>/dev/null",
                timeout=10,
            ).strip()
            if path and path != "gpg":
                return path
        except Exception:
            pass
        return None

    # --- The kept copy of the unpacked game (PAD-2409) ---

    def _kept_game_cmd(self, verb, fun, *more):
        """tools/bof_emu/bofstore.py's command line for *fun*, or None when
        the tool is not there."""
        from .custom_modes import tools_dir
        tool = os.path.join(os.path.dirname(tools_dir()), "bofstore.py")
        if not os.path.isfile(tool):
            return None
        words = ["python3", self.executor.to_exec_path(tool), verb,
                 "--fun", self.executor.to_exec_path(fun)]
        cmd = " ".join(shlex.quote(str(w)) for w in words + list(more))
        if _platform() == "darwin":
            # a Mac without Apple's developer tools has only a stand-in
            # python3, and calling that one opens an install window
            cmd = ('{ [ "$(command -v python3)" != /usr/bin/python3 ] || '
                   "xcode-select -p >/dev/null 2>&1; } && " + cmd)
        return cmd

    def _run_kept_game(self, verb, fun, folder, desc, *more):
        """Run ``bofstore.py`` *verb* on *folder* with its progress shown.
        Returns its exit code, 0 when it did it.  Only a cancel stops the
        run: whatever else goes wrong, the game is unpacked the long way."""
        try:
            room = space_keeper.wsl_room()
            cmd = self._kept_game_cmd(
                verb, fun, "--dir", folder,
                "--spare", space_keeper.FLOOR_BYTES,
                *(["--room", max(0, int(room))] if room is not None else []),
                *more)
            if not cmd:
                return -1
            last = -1
            for line in self.executor.stream(cmd + " 2>&1",
                                             timeout=TAR_EXTRACT_TIMEOUT):
                if self._cancelled:
                    self.executor.kill()
                    self._check_cancel()
                m = re.search(r"Completed:\s*(\d+)%", line)
                if m and int(m.group(1)) > last:
                    last = int(m.group(1))
                    self._bp(last, 100, desc)
            return 0
        except PipelineError:
            raise
        except Exception as e:                              # noqa: BLE001
            self._check_cancel()
            return getattr(e, "returncode", None) or -1

    def _drop_file(self, path):
        """A temp file no later step reads: its room is wanted now."""
        try:
            self.executor.run(f"rm -f {path!r} 2>/dev/null; true", timeout=30)
        except Exception:                                   # noqa: BLE001
            pass

    def _take_kept_game(self, fun, folder, *more):
        """The kept game copied to *folder*: True when it is there."""
        if self._run_kept_game("take", fun, folder,
                               "Copying the unpacked game...", *more) != 0:
            return False
        self._log("Used the unpacked game kept from an earlier run.",
                  "success")
        return True

    def _stash_project(self, tar, folder):
        """PAD-2482: the project PAD put after the end of the decrypted archive *tar*, into the unpacked game's
        ``.from_card``: a dot-entry travels with the kept game and to the project, and never into an update."""
        from ...core import project_carrier as PC
        try:
            seen = self.executor.run("tail -c %d %r | head -c 16 | od -An -v -tx1" % (PC.GZ_MARK, tar), timeout=30)
            size = PC.gz_tail_size(bytes.fromhex("".join(seen.split())))
            if not size:
                return
            to = "%s/%s" % (folder, PC.STASH_DIR)
            self.executor.run("mkdir -p %r && tail -c %d %r | gzip -dc > %r"
                              % (to, size, tar, to + "/" + PC.NAME), timeout=TAR_EXTRACT_TIMEOUT)
        except (CommandError, ValueError) as e:
            self._log("The project in this update could not be read: %s" % e, "warning")

    def _project_tail(self):
        """PAD-2482: the file that goes into the update after the end of its archive, where the machine's own
        unpacking has stopped reading: the project.  None for none."""
        from ...core import project_carrier as PC
        got = self.carry.packed() if self.carry is not None else None
        if not got:
            return None
        with open(got + ".tail", "wb") as out:
            PC.write_tail(got, out, True)
        return got + ".tail"

    def _keep_game(self, fun, folder, *more):
        """Keep the game just unpacked in *folder*, before anything changes
        it."""
        rc = self._run_kept_game("keep", fun, folder,
                                 "Keeping the unpacked game...", *more)
        if rc == 3:
            self._log("Not enough free space to keep the unpacked game, so "
                      "the next run unpacks it again.", "info")
        if rc != 0:
            return
        self._log("Kept the unpacked game, so the next run can skip this "
                  "step.", "info")
        if space_keeper.trim_games_soon():
            return
        try:
            self.executor.run(self._kept_game_cmd("trim", fun), timeout=60)
        except Exception:                                   # noqa: BLE001
            pass

    def _gdre_prefix(self):
        """Return the shell prefix to invoke GDRE Tools headlessly.

        Only packs without a Godot 4 file directory reach GDRE at all
        (see :func:`pick_pck_unpacker`); every current BOF build is
        unpacked and repacked natively."""
        if _platform() == "darwin":
            # fetched the first time a pack needs it (PAD-2090); a failure
            # leaves the path missing, and bash then says so
            why = _mac_gdre_fetch(getattr(self, "_log", None))
            if why and getattr(self, "_log", None):
                self._log("GDRE Tools: %s." % why, "error")
            return (
                "GODOT_SILENCE_ROOT_WARNING=1 "
                f"'{_mac_gdre_binary()}' --headless "
            )
        # Linux / WSL: needs xvfb for headless display
        from ...core.gdre_linux import WSL_PATH
        return (
            (WSL_PATH if _platform() == "win32" else "") +
            "DISPLAY= WAYLAND_DISPLAY= "
            "GODOT_SILENCE_ROOT_WARNING=1 "
            "LD_LIBRARY_PATH=/opt/gdre_tools "
            "xvfb-run -a /opt/gdre_tools/gdre_tools.x86_64 --headless "
        )

    def run(self):
        raise NotImplementedError


def _platform():
    """``sys.platform``, behind a name a capture can stand in for."""
    return sys.platform


def _mac_gdre_binary():
    """Where a Mac's GDRE Tools is: the pinned macOS release the app fetches
    the first time a pack needs it (PAD-2090, :mod:`core.gdre_mac`).  Only
    packs without a Godot 4 file directory ever need it."""
    from ...core import gdre_mac
    return gdre_mac.binary()


def _mac_gdre_fetch(log=None):
    """Fetch GDRE Tools onto this Mac if it isn't there yet; why it couldn't
    be, or "" once it is."""
    from ...core import gdre_mac
    try:
        gdre_mac.ensure(log)
    except gdre_mac.GdreMacError as e:
        return str(e)
    return ""


def pick_pck_unpacker(local_binary):
    """Which unpacker a Godot binary's PCK gets, as ``(name, detail)``:

    * ``"directory"`` - the pack carries a Godot 4 file directory that
      :mod:`pck_directory` can read: format v3 (Godot 4.5, Dune and
      Winchester) or format v2 (Godot 4.0-4.4, Labyrinth's January 2026
      code, PAD-223).  Every current BOF build does, and that directory is what
      the running game itself uses to find each resource, so the native
      extractor writes every entry from its exact offset and size with no
      GDRE Tools involved.
    * ``"may"`` - no readable directory, but BOF's May 2026+ custom layout
      (:func:`may_extractor.is_may_format`); the native sidecar scan.
    * ``"gdre"`` - neither: a Godot 3 (format v1) stock pack.  GDRE
      Tools is the only thing that can unpack it.

    Labyrinth's January 2026 code used to go to GDRE Tools because the
    choice was made on ``is_may_format`` alone, which says no to a stock
    pack whose first entry is a compiled script.  On a Mac, where nothing
    installs GDRE Tools, that extract "succeeded" with an empty pck/ folder
    (PAD-222).  The PAD-222 fix read format v3 only, but that pack is
    Godot 4.4.1 (format v2), so it still went to GDRE (PAD-223).
    """
    from . import pck_directory
    from .may_extractor import find_pck_section, is_may_format

    dir_note = ""
    pckdir = None
    try:
        pckdir = pck_directory.read(local_binary)
    except pck_directory.DirectoryError as ex:
        dir_note = f"the pack's file directory is present but unreadable ({ex})"
    except Exception as ex:                             # noqa: BLE001
        dir_note = f"could not read the pack's file directory ({ex})"
    if pckdir is not None:
        return "directory", (
            f"{len(pckdir.entries)} entries, "
            f"{'encrypted' if pckdir.encrypted else 'plaintext'} directory")
    try:
        pck_start, _pck_end = find_pck_section(local_binary)
        with open(local_binary, "rb") as f:
            f.seek(pck_start)
            head = f.read(200)
    except Exception as ex:                             # noqa: BLE001
        return "gdre", f"could not read the PCK header ({ex})"
    if is_may_format(head):
        return "may", "BOF May 2026+ custom layout"
    return "gdre", dir_note or "no Godot 4 file directory in this pack"


def missing_gdre_text(platform=None, detail="", fetch=""):
    """What Extract says when a pack needs GDRE Tools and there is none
    where this plugin runs.  Spelled for *platform* (``sys.platform`` by
    default).  *detail* is :func:`pick_pck_unpacker`'s reason."""
    platform = platform or _platform()
    why = (f"This game's code is an older Godot pack ({detail}), and only "
           f"GDRE Tools can unpack it.")
    if platform == "darwin":
        return (f"{why}\n\nGDRE Tools is not installed on this Mac (looked "
                f"for {_mac_gdre_binary()}){': ' + fetch if fetch else ''}. "
                f"Current Labyrinth, Dune and "
                f"Winchester code needs no GDRE Tools; if this is an older "
                f".fun, extract it on a Windows PC with the prerequisites "
                f"installed.")
    return (f"{why}\n\nGDRE Tools was not found. Click Install Missing on "
            f"the Prerequisites strip, then extract again.")


def missing_gpg_text(platform=None):
    """What Extract / Write say when there is no gpg where they run.

    Spelled for *platform* (``sys.platform`` by default): the .fun is
    GPG-encrypted, so nothing can be read from it without GnuPG, and the
    fix differs by desktop - on a Mac, Install Missing on the Prerequisites
    strip installs it with Homebrew; on Windows it is a WSL package; on
    Linux a distro package.  cooltoy's Mac was told to check the file for
    corruption instead (PAD-220).
    """
    platform = platform or sys.platform
    head = ("GnuPG (gpg) is not installed, and the .fun file is "
            "GPG-encrypted, so nothing can be read from it until it is.")
    if platform == "darwin":
        fix = ("Press Install Missing on the Prerequisites strip (it "
               "installs gnupg with Homebrew or MacPorts, whichever this "
               "Mac has), or run: brew install gnupg")
    elif platform == "win32":
        fix = ("Press Install Missing on the Prerequisites strip, or in "
               "WSL run: sudo apt-get install gnupg")
    else:
        fix = "Install it with your package manager: apt-get install gnupg"
    return "%s\n\n%s\n\nThen try again." % (head, fix)


def _gpg_absent_output(output):
    """True when a decrypt's shell output says gpg itself was not there."""
    text = (output or "").lower()
    return "gpg" in text and ("command not found" in text
                              or "no such file or directory" in text)


def check_prerequisites(executor):
    """Check that gpg is available in the executor environment.

    Returns a list of (name, passed, message) tuples.
    """
    results = []

    # Executor availability
    ok, msg = executor.check_available()
    executor_name = type(executor).__name__
    if "Wsl" in executor_name:
        label = "WSL2"
    elif "Mac" in executor_name:
        label = "macOS"
    else:
        label = "System"
    results.append((label, ok, msg))

    if not ok:
        return results

    # gpg — check common paths directly from Python first (avoids bash PATH issues)
    gpg_path = None
    if sys.platform != "win32":
        for candidate in [
            "/opt/homebrew/bin/gpg", "/usr/local/bin/gpg",
            "/usr/local/MacGPG2/bin/gpg", "/opt/local/bin/gpg", "/usr/bin/gpg",
        ]:
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                gpg_path = candidate
                break
    if gpg_path:
        results.append(("gpg", True, gpg_path))
    else:
        try:
            executor.run("gpg --version > /dev/null 2>&1", timeout=10)
            gpg_path = executor.run(
                "command -v gpg 2>/dev/null || which gpg 2>/dev/null || echo gpg",
                timeout=10,
            ).strip()
            results.append(("gpg", True, gpg_path))
        except Exception:
            if sys.platform == "darwin":
                msg = "Not found — install with: brew install gnupg"
            else:
                msg = "Not found — install with: apt-get install gnupg"
            results.append(("gpg", False, msg))

    # tar
    try:
        executor.run("tar --version > /dev/null 2>&1", timeout=10)
        results.append(("tar", True, "available"))
    except Exception:
        results.append(("tar", False, "Not found — install with: apt-get install tar"))

    # gdre_tools (optional — for Godot PCK extraction)
    try:
        local_bin = os.path.expanduser("~/.local/bin/gdre_tools")
        path = executor.run(
            f"which gdre_tools 2>/dev/null || "
            f"(test -x '{local_bin}' && echo '{local_bin}') || "
            f"echo MISSING",
            timeout=10,
        ).strip()
        if "MISSING" in path or not path:
            results.append(("gdre_tools", False,
                            "Optional — click Install Missing to download automatically"))
        else:
            results.append(("gdre_tools", True, path.strip()))
    except Exception:
        results.append(("gdre_tools", False,
                        "Optional — click Install Missing to download automatically"))

    # cwebp (for texture reimport during Write)
    try:
        executor.run("cwebp -version > /dev/null 2>&1", timeout=5)
        results.append(("cwebp", True, "available"))
    except Exception:
        results.append(("cwebp", False,
                        "Optional — click Install Missing to download automatically"))

    return results


def detect_game(fun_path):
    """Return the game key for a given .fun file path, or None if unknown.

    The GPG-era titles are matched by exact filename.  Bon Jovi's update
    files carry a version date (``bon-jovi_YYYY.MM.DD.fun``), so it is matched
    by filename prefix and, as a fallback for a renamed file, by sniffing the
    systemd-DDI container (a cheap GPT + EROFS header read)."""
    filename = os.path.basename(fun_path).lower()
    key = FUN_FILE_TO_GAME.get(filename)
    if key:
        return key
    if filename.endswith(".fun"):
        if filename.startswith("bon-jovi") or filename.startswith("bonjovi"):
            return "bonjovi"
        try:
            from .ddi_container import is_ddi
            if is_ddi(fun_path):
                return "bonjovi"
        except Exception:
            pass
    return None


def export_mod_pack(assets_folder, zip_path, log_cb=None, progress_cb=None):
    """Package only modified files (per .checksums.md5) into a zip.

    Returns (num_changed, zip_path).
    """
    checksums_file = os.path.join(assets_folder, CHECKSUMS_FILE)
    if not os.path.isfile(checksums_file):
        raise FileNotFoundError(f"No {CHECKSUMS_FILE} found in {assets_folder}")

    baseline = _read_baseline(assets_folder)

    changed = modified_files(assets_folder, baseline)

    if not changed:
        raise ValueError("No modified files found. Modify some files first.")

    if log_cb:
        log_cb(f"Packing {len(changed)} modified file(s)...", "info")

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, rel_path in enumerate(changed):
            abs_path = os.path.join(assets_folder, rel_path)
            zf.write(abs_path, rel_path)
            if progress_cb:
                progress_cb(i + 1, len(changed), rel_path)

    return len(changed), zip_path


def import_mod_pack(zip_path, assets_folder, log_cb=None, progress_cb=None):
    """Extract a mod pack zip into the assets folder. Returns number of files."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        if log_cb:
            log_cb(f"Importing {len(names)} file(s)...", "info")
        for i, name in enumerate(names):
            zf.extract(name, assets_folder)
            if progress_cb:
                progress_cb(i + 1, len(names), name)
    return len(names)


def _read_baseline(folder):
    """``{rel path: md5}`` from *folder*'s ``.checksums.md5``.  Extracts
    before PAD-2125 wrote it in the Windows code page, so a line that isn't
    UTF-8 is read as cp1252."""
    baseline = {}
    path = os.path.join(folder, CHECKSUMS_FILE)
    if not os.path.isfile(path):
        return baseline
    with open(path, "rb") as f:
        for raw in f:
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError:
                line = raw.decode("cp1252", "replace")
            line = line.strip()
            if "\t" in line:
                rel, md5 = line.rsplit("\t", 1)
                baseline[rel.replace("\\", "/")] = md5
    return baseline


def _generate_checksums(folder, log_cb, progress_cb, cancel=None):
    """Walk folder and write .checksums.md5. Returns file count."""
    return generate_checksums(folder, log_cb, progress_cb, cancel=cancel)


# ---------------------------------------------------------------------------
# Decrypt pipeline
# ---------------------------------------------------------------------------

class DecryptPipeline(_BasePipeline):
    """GPG decrypt a .fun file and extract the Godot binary (and optionally unpack PCK)."""

    PLAN_KIND = "bof-extract"
    PLAN_PHASES = (
        ("Checking the game file", 2),
        ("Decrypting the update", 60),
        ("Unpacking the files", 120),
        ("Taking checksums", 15),
        ("Tidying up", 5),
    )

    def __init__(self, fun_path, output_dir, executor,
                 log_cb, phase_cb, progress_cb, done_cb,
                 unpack_pck=False, godot_project=False, videos_only=False):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.fun_path = fun_path
        self.output_dir = output_dir
        self.executor = executor
        self.unpack_pck = unpack_pck
        #: PAD-2125: also save the game as a Godot editor project
        self.godot_project = godot_project
        # The Video tab's quality check and source search need the clips
        # alone: skip the editable-format conversion and the checksums
        # (PAD-2127).
        self.videos_only = videos_only
        self._tmp_dir = None

    def _extract_ddi_binaries(self, game_key):
        """Bon Jovi: the ``.fun`` is a systemd disk image (GPT -> EROFS), not
        a GPG tarball.  Pull its game binaries into the output dir; the shared
        PCK-unpack path then runs exactly as it does for the GPG games."""
        from .ddi_container import extract_game_binaries, DdiError
        self._set_phase(1)
        self._log("Reading Barrels of Fun update image (systemd disk image)...",
                  "info")
        self._progress(0, 100, "Reading update image...")

        def _p(done, total, label):
            self._progress(int(100 * done / max(total, 1)), 100, label)

        try:
            written = extract_game_binaries(
                self.fun_path, self.output_dir,
                log_cb=self._log, progress_cb=_p)
        except DdiError as e:
            raise PipelineError(
                "Extract",
                f"Couldn't read the Barrels of Fun update image:\n{e}")
        except Exception as e:
            raise PipelineError("Extract",
                                f"Couldn't read the update image: {e}")
        if not written:
            raise PipelineError(
                "Extract",
                "No game binaries were found inside the update image.")
        self._set_phase(2)
        self._log(
            f"Extracted {len(written)} game "
            f"binar{'y' if len(written) == 1 else 'ies'} from the image.",
            "success")
        self._check_cancel()

    def _gpg_decrypt_untar(self, game_key, game_info):
        passphrase = game_info["passphrase"]
        fun_wsl = self.executor.to_exec_path(self.fun_path)
        out_wsl = self.executor.to_exec_path(self.output_dir)
        self._set_phase(1)
        if self._take_kept_game(self.fun_path, out_wsl, "--plain"):
            self._set_phase(2)
            self._check_cancel()
            return
        gpg_bin = self._resolve_gpg()
        if not gpg_bin:
            raise PipelineError("Decrypt", missing_gpg_text())
        self._log(f"Using gpg: {gpg_bin}", "info")

        # Phase 1 — Decrypt
        self._log(f"Decrypting {os.path.basename(self.fun_path)} with GPG...", "info")
        self._progress(0, 100, "GPG decrypting...")

        fun_size = os.path.getsize(self.fun_path)
        # Stage under /var/tmp, not /tmp: a large game's decrypted tarball +
        # extracted tree can run to several GiB, and on WSL configs where
        # systemd mounts /tmp as a RAM-backed tmpfs that staging truncates once
        # it exceeds RAM.  /var/tmp is always on the persistent ext4 disk.
        tmp_tar_wsl = self._tmp_tar_wsl = _wsl_tmp(game_key, ".tar.gz")
        try:
            with self._poll_file_progress(tmp_tar_wsl, fun_size, "Decrypting..."):
                self.executor.run(
                    f"{gpg_bin} --batch --yes --passphrase={passphrase!r} "
                    f"--decrypt --output {tmp_tar_wsl!r} {fun_wsl!r} 2>&1",
                    timeout=GPG_DECRYPT_TIMEOUT,
                )
        except CommandError as e:
            if _gpg_absent_output(e.output):
                raise PipelineError("Decrypt", missing_gpg_text())
            raise PipelineError("Decrypt",
                f"GPG decryption failed:\n{e.output}\n\n"
                f"Check that the .fun file is not corrupted.")
        self._log("GPG decryption complete.", "success")
        self._check_cancel()

        # Phase 2 — Extract tar
        self._set_phase(2)
        self._log("Extracting archive...", "info")
        self._progress(0, 100, "Extracting tar.gz...")

        # Get compressed size to estimate extraction progress.
        # Uncompressed is typically ~2x the .tar.gz; we poll du -sb on the
        # output directory vs that estimate.
        tar_size = 0
        try:
            tar_size = int(self.executor.run(
                f"stat -f%z {tmp_tar_wsl!r} 2>/dev/null || stat -c%s {tmp_tar_wsl!r} 2>/dev/null || echo 0",
                timeout=10,
            ).strip())
        except Exception:
            pass
        estimated_uncompressed = tar_size * 2 if tar_size else 0

        tmp_extract_wsl = self._tmp_extract_wsl = _wsl_tmp(game_key, "_extracted")
        try:
            self.executor.run(
                f"rm -rf {tmp_extract_wsl!r} && mkdir -p {tmp_extract_wsl!r}",
                timeout=30,
            )
            with self._poll_file_progress(
                tmp_extract_wsl, estimated_uncompressed, "Extracting..."
            ) if estimated_uncompressed else _nullctx():
                self.executor.run(
                    f"tar -xzf {tmp_tar_wsl!r} -C {tmp_extract_wsl!r} 2>&1",
                    timeout=TAR_EXTRACT_TIMEOUT,
                )
        except CommandError as e:
            raise PipelineError("Extract", f"Archive extraction failed:\n{e.output}")
        self._stash_project(tmp_tar_wsl, tmp_extract_wsl)

        # List extracted contents
        try:
            contents = self.executor.run(
                f"ls -lh {tmp_extract_wsl!r}", timeout=10
            ).strip()
            for line in contents.split("\n"):
                if line.strip():
                    self._log(f"  {line.strip()}", "info")
        except Exception:
            pass

        self._log("Archive extracted.", "success")
        self._check_cancel()

        # Copy extracted files to output directory
        self._log(f"Copying to output folder...", "info")
        try:
            self.executor.run(
                f"cp -r {tmp_extract_wsl!r}/. {out_wsl!r}/ 2>&1",
                timeout=TAR_EXTRACT_TIMEOUT,
            )
        except CommandError as e:
            raise PipelineError("Extract", f"Copy to output failed:\n{e.output}")

        # Nothing has changed the staging tree, so it becomes the kept copy.
        self._drop_file(tmp_tar_wsl)
        self._keep_game(self.fun_path, tmp_extract_wsl, "--move")

    def run(self):
        self.begin_plan()
        try:
            self._run()
        except PipelineError as e:
            self._done(False, e.message)
        except Exception as e:
            self._done(False, f"Unexpected error: {e}")

    def _run(self):
        # Phase 0 — Detect
        self._set_phase(0)
        self._log("Detecting game...", "info")
        game_key = detect_game(self.fun_path)
        if game_key is None:
            raise PipelineError("Detect",
                f"Unrecognized file: {os.path.basename(self.fun_path)}\n"
                f"Expected one of: {', '.join(FUN_FILE_TO_GAME.keys())}")
        game_info = GAME_DB[game_key]
        self._log(f"Game detected: {game_info['display']}", "success")
        self._check_cancel()

        # Verify output path is accessible from executor
        os.makedirs(self.output_dir, exist_ok=True)
        ok, msg = self.executor.check_path_accessible(self.output_dir)
        if not ok:
            raise PipelineError("Detect", msg)
        if not self.videos_only:
            self.feed.begin()

        container = game_info.get("container", "gpg")
        out_wsl = self.executor.to_exec_path(self.output_dir)
        if container == "ddi":
            self._extract_ddi_binaries(game_key)
        else:
            self._gpg_decrypt_untar(game_key, game_info)

        # Find the Godot binary
        binary_name = ""
        try:
            # Largest .x86_64 is the main game: a Bon Jovi image bundles a
            # second title (JayAndBob.x86_64, ~140 MB) next to the 5.9 GB
            # main binary, and `head -1` could otherwise pick the wrong one.
            # For the single-binary GPG games this is just that one binary.
            binary_name = self.executor.run(
                f"find {out_wsl!r} -name '*.x86_64' -type f -printf '%s\\t%p\\n' "
                f"| sort -rn | head -1 | cut -f2-",
                timeout=15,
            ).strip()
            if binary_name:
                size = self.executor.run(
                    f"du -h {binary_name!r} | cut -f1", timeout=10
                ).strip()
                self._log(f"Godot binary: {os.path.basename(binary_name)} ({size})",
                          "success")
        except Exception:
            pass

        # Patch BOF's custom "GBOF" PCK magic back to stock "GDPC" so the
        # output binary works with GDRE Tools and any other Godot tooling.
        # No-op for older BOF releases that still use GDPC.
        if binary_name:
            self._log("Checking PCK magic for BOF custom marker...", "info")
            _patch_pck_magic(self.executor, binary_name,
                             _BOF_PCK_MAGIC, _GODOT_PCK_MAGIC, self._log)

        # Optional: unpack PCK.  ``unpack_error`` is why it did not happen
        # when it did not; the run then ends as a failure that says so,
        # instead of "assets extracted to pck/" over an empty folder.
        unpack_error = ""
        if self.unpack_pck:
            self._set_phase(2)  # still in extract phase visually

            # Which unpacker: the pack's own Godot 4 file directory
            # (every current BOF build; native, no GDRE Tools), BOF's May
            # custom layout (native sidecar scan), or - for an older
            # stock pack only - GDRE Tools.
            local_binary = (os.path.join(self.output_dir,
                                          os.path.basename(binary_name))
                            if binary_name else None)
            unpacker, unpack_detail = "gdre", "no local copy of the binary"
            if local_binary and os.path.isfile(local_binary):
                unpacker, unpack_detail = pick_pck_unpacker(local_binary)
            if unpacker == "directory":
                self._log(
                    f"Godot pack with its own file directory "
                    f"({unpack_detail}) — unpacking natively; GDRE Tools "
                    f"is not needed.", "info")
            elif unpacker == "may":
                self._log(
                    "Detected BOF May 2026+ custom PCK format "
                    "— using native extractor (GDRE can't read this format).",
                    "info")
            else:
                self._log(
                    f"Older Godot pack ({unpack_detail}) — only GDRE Tools "
                    f"can unpack it.", "info")
            use_may_extractor = unpacker in ("directory", "may")

            if use_may_extractor:
                from .may_extractor import extract_pck
                from .source_converter import convert_imported_tree
                pck_win = os.path.join(self.output_dir, "pck")
                try:
                    # Extract phase drives the progress bar over the first
                    # 80% of the range; the source converter (much faster
                    # but still 2-5s of work on a Dune-sized PCK) gets the
                    # last 20%.  Without the split the bar would jump
                    # from 100% (after extract) back down — confusing.
                    def _extract_progress(cur, total, label):
                        pct = int(80 * cur / max(total, 1))
                        self._progress(pct, 100, label)

                    def _convert_progress(cur, total, label):
                        pct = 80 + int(20 * cur / max(total, 1))
                        self._progress(pct, 100, label)

                    stats = extract_pck(local_binary, pck_win,
                                        log_cb=self._log,
                                        progress_cb=_extract_progress)
                    if stats.get("via_directory"):
                        # The directory path knows exactly how many files
                        # there are and has md5-checked every one, so report
                        # that instead of the marker scan's adjacent/simple
                        # split (which is meaningless here).
                        self._log(
                            f"PCK extracted: {stats['files_written']} of "
                            f"{stats['directory_count']} files "
                            f"({stats['md5_ok']} checksum-verified, "
                            f"{stats['rscc_count']} Zstd-decompressed, "
                            f"{stats['total_bytes'] / 1024 / 1024:.1f} MB).",
                            "success")
                    else:
                        self._log(
                            f"PCK extracted: {stats['files_written']} files "
                            f"({stats['adjacent_count']} imported + "
                            f"{stats['sequential_count']} scripts/scenes, "
                            f"{stats['rscc_count']} Zstd-decompressed, "
                            f"{stats['total_bytes'] / 1024 / 1024:.1f} MB).",
                            "success")
                    if stats["unpaired_simple"]:
                        self._log(
                            f"  {len(stats['unpaired_simple'])} sidecar paths "
                            f"had no extractable file data.", "warning")

                    # Convert imported binaries into editable formats
                    # (.wav/.ogg/.webp/.ogv/.ttf/.otf) so the user can
                    # play / view / edit them in standard tools.  Saves
                    # under pck/_EDITABLE ASSETS/ alongside the imported tree.
                    # Video is deliberately absent from this list: BOF's
                    # clips are standalone .ogv PCK entries, already sitting
                    # at pck/assets/videos/ in a playable form.  Only the
                    # imported Godot binaries need decoding.
                    if not self.videos_only:
                        self.feed.landed_tree("pck", final=True)
                        self.feed.kind_done("video")
                        self._log(
                            "Converting imported assets to editable formats "
                            "(audio→wav, textures→webp, fonts→ttf/otf)...",
                            "info")
                    from .source_converter import EDITABLE_DIR_NAME
                    src_dir = os.path.join(pck_win, EDITABLE_DIR_NAME)
                    conv_stats = ({"success": False} if self.videos_only
                                  else convert_imported_tree(
                                      pck_win, src_dir, log_cb=self._log,
                                      progress_cb=_convert_progress,
                                      feed=self.feed,
                                      feed_sub=f"pck/{EDITABLE_DIR_NAME}",
                                      cancel_cb=lambda: self._cancelled))
                    self._check_cancel()
                    if conv_stats["success"]:
                        ext_summary = ", ".join(
                            f"{n} {ext}" for ext, n in
                            sorted(conv_stats["by_ext"].items(),
                                   key=lambda kv: -kv[1]))
                        self._log(
                            f"Editable files: {ext_summary}",
                            "success")
                        self._log(
                            f"To mod the game, edit any file in "
                            f"{src_dir} and switch to the Write tab.",
                            "success")
                        if self.log_link:
                            self.log_link(
                                f"Open {os.path.basename(src_dir)}/ folder",
                                src_dir)
                    self._progress(100, 100,
                                   f"{stats['files_written']} files extracted")
                except PipelineError:
                    raise                    # canceled
                except Exception as e:
                    unpack_error = f"The native PCK unpack failed: {e}"
                    self._log(unpack_error, "error")
                # Skip GDRE path entirely
            elif (_platform() == "darwin"
                  and not os.path.isfile(_mac_gdre_binary())
                  and (fetch_why := _mac_gdre_fetch(self._log))):
                # Say so before bash does ("No such file or directory"
                # under a success banner was cooltoy's PAD-222).
                unpack_error = missing_gdre_text("darwin", unpack_detail,
                                                 fetch_why)
                self._log(unpack_error, "error")
            else:
                self._log("Unpacking Godot PCK with GDRE Tools...", "info")
                self._progress(0, 100, "Starting...")
                try:
                    pck_out = f"{out_wsl}/pck"
                    binary_wsl = binary_name if binary_name else f"{out_wsl}/GDCraze.x86_64"
                    gdre_prefix = self._gdre_prefix()

                    # GDRE outputs phase progress as "Phase name... [===] XX%" separated
                    # by \r (not \n), so we split each streamed line on \r and parse.
                    # Poll the Windows-side pck folder in a background thread.
                    # We parse "Verified X files" from GDRE output to set the extraction
                    # total; the export phase writes additional converted files beyond that.
                    pck_win = os.path.join(self.output_dir, "pck")
                    os.makedirs(pck_win, exist_ok=True)
                    baseline = sum(len(fs) for _, _, fs in os.walk(pck_win))
                    _stop_poll = threading.Event()
                    _last_count = [0]
                    _extract_done = [False]
                    _extract_snap = [0]
                    _LOG_EVERY = 500

                    def _poll_pck():
                        prev_logged = 0
                        while not _stop_poll.is_set():
                            raw = sum(len(fs) for _, _, fs in os.walk(pck_win))
                            count = max(0, raw - baseline)
                            _last_count[0] = count
                            if _extract_done[0]:
                                converted = max(0, count - _extract_snap[0])
                                self._progress(0, 0,
                                               f"Converting resources... {converted} converted")
                                if converted - prev_logged >= _LOG_EVERY and converted > 0:
                                    prev_logged = (converted // _LOG_EVERY) * _LOG_EVERY
                                    self._log(f"  {converted} resources converted...", "info")
                            else:
                                self._progress(0, 0, f"Extracting... {count} files")
                                if count - prev_logged >= _LOG_EVERY and count > 0:
                                    prev_logged = (count // _LOG_EVERY) * _LOG_EVERY
                                    self._log(f"  {count} files extracted...", "info")
                            _stop_poll.wait(1.0)

                    poll_thread = threading.Thread(target=_poll_pck, daemon=True)
                    poll_thread.start()

                    _extracted_re = re.compile(r'Extracted (\d+) files')
                    _skip = ("Godot Engine", "input_file", "Input files", "GDRE Tools",
                             "Ubuntu", "Loading import", "Loading GDScript",
                             "Reading PCK", "Extracting files", "Exporting resources",
                             "Reading folder", "Generating filesystem")
                    try:
                        for raw in self.executor.stream(
                            f"mkdir -p {pck_out!r} && "
                            f"{gdre_prefix} --recover={binary_wsl!r} --output={pck_out!r} 2>&1",
                            timeout=GDRE_TIMEOUT,
                        ):
                            for chunk in raw.split('\r'):
                                chunk = chunk.strip()
                                if not chunk:
                                    continue
                                em = _extracted_re.search(chunk)
                                if em:
                                    _extract_done[0] = True
                                    _extract_snap[0] = _last_count[0]
                                    self._log(f"  {chunk}", "info")
                                    self._log("  Converting resources to source formats"
                                              " (decompiling scripts, textures → PNG, etc.)...",
                                              "info")
                                    continue
                                if any(chunk.startswith(s) for s in _skip):
                                    continue
                                if any(tag in chunk for tag in ("ERROR", "WARN")):
                                    self._log(f"  {chunk}", "warning")
                                else:
                                    self._log(f"  {chunk}", "info")
                    finally:
                        _stop_poll.set()
                        poll_thread.join(timeout=2)

                    final = _last_count[0]
                    self._progress(100, 100, f"{final} files extracted")
                    self._log(f"PCK unpacked to pck/ subfolder ({final} files).",
                              "success")
                except CommandError as e:
                    unpack_error = (
                        f"GDRE Tools failed (PCK may still be usable as "
                        f"binary): {e.output}")
                    self._log(unpack_error, "error")

        if self.godot_project and not unpack_error:
            self._godot_project(binary_name)

        # Phase 3 — Checksums
        self._set_phase(3)
        if not self.videos_only:
            self._log("Generating baseline checksums...", "info")
            _generate_checksums(self.output_dir, self._log,
                                lambda c, t, d: self._progress(c, t, d),
                                cancel=lambda: self._cancelled)
        self._check_cancel()

        # Phase 3 — Cleanup
        self._set_phase(3)
        self._log("Cleaning up temporary files...", "info")
        try:
            self.executor.run(
                "rm -rf %s 2>/dev/null; true" % " ".join(
                    repr(p) for p in (getattr(self, "_tmp_tar_wsl", None),
                                      getattr(self, "_tmp_extract_wsl", None)) if p),
                timeout=30,
            )
        except Exception:
            pass
        self._log("Cleanup complete.", "success")

        if unpack_error:
            # The .fun was decrypted, but pck/ is empty: the Replace tabs
            # would show nothing and a Write would have nothing to patch.
            # That is a failed extract, and it says why.
            self._done(False,
                f"{game_info['display']} was decrypted, but its game "
                f"assets were NOT unpacked, so there is nothing for the "
                f"Replace tabs to show.\n\n{unpack_error}\n\n"
                f"Output: {self.output_dir}")
            return
        tail = ("Game assets extracted to the pck/ subfolder."
                if self.unpack_pck else "")
        self._done(True,
            f"{game_info['display']} decrypted successfully.\n\n"
            f"Output: {self.output_dir}\n\n{tail}".rstrip())


    def _godot_project(self, binary_name):
        """PAD-2125: the game's Godot pack as a project the Godot editor
        opens, in ``godot_project/``."""
        from . import godot_project as GPJ
        local = (os.path.join(self.output_dir, os.path.basename(binary_name))
                 if binary_name else "")
        if not (local and os.path.isfile(local)):
            self._log("Godot project left out: no copy of the game program "
                      "in the output folder.", "warning")
            return
        self._log("Saving the game's Godot screens as a Godot editor "
                  "project...", "info")
        self._progress(0, 100, "Godot project...")
        try:
            GPJ.extract(local, self.output_dir, self._log,
                        cancel=lambda: self._cancelled,
                        executor=self.executor)
        except Exception as e:                            # noqa: BLE001
            self._log(f"Godot project left out: {e}", "warning")
            return
        # PAD-2159: the scenes' and scripts' screen text, for the Text tab
        from ..stern import godot_text
        godot_text.extract_text(self.output_dir, self._log)


# ---------------------------------------------------------------------------
# Modify (re-encrypt) pipeline
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Update-version date helpers
# ---------------------------------------------------------------------------
# The game applies a .fun only when the YYYY.MM.DD on line 2 of the embedded
# updated_bash_profile / updated_updatecode (the line after "Godot Code looks
# for the date on the next line") is newer than what's installed.  Extract
# copies those files into the assets folder, so the GUI can read the baseline
# host-side; the Write pipeline bumps it executor-side at build time.

_UPDATE_VERSION_FILES = ("updated_bash_profile", "updated_updatecode")
_UPDATE_VERSION_RE = re.compile(r"(20\d{2})\.(\d{2})\.(\d{2})")
# Per-game working-folder marker remembering the last date Write emitted, so
# successive rebuilds from the same folder keep climbing instead of colliding.
MODVERSION_FILE = ".bof_modversion"


def parse_update_date(text):
    """Return the ``datetime.date`` embedded in *text* (YYYY.MM.DD), or None."""
    import datetime as _dt
    m = _UPDATE_VERSION_RE.search(text or "")
    if not m:
        return None
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def peek_next_update_version(assets_dir):
    """Host-side preview of the update-version dates for *assets_dir*.

    Returns ``(baseline_date, next_date_str)`` where ``baseline_date`` is the
    stock version embedded in the extracted files and ``next_date_str`` is the
    ``YYYY.MM.DD`` the next auto Write would stamp (one day past the later of
    the baseline and the last-emitted marker).  Returns ``(None, None)`` when
    the folder has no readable BOF update-version files (e.g. a non-BOF or
    partial extract).  The GUI uses this to show the concrete date; the Write
    pipeline computes the same value executor-side at build time.
    """
    import datetime as _dt

    baseline = None
    for fname in _UPDATE_VERSION_FILES:
        try:
            with open(os.path.join(assets_dir, fname), "r",
                      encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            continue
        d = parse_update_date(lines[1]) if len(lines) >= 2 else None
        if d:
            baseline = d if baseline is None else max(baseline, d)

    if baseline is None:
        return None, None

    last = None
    try:
        with open(os.path.join(assets_dir, MODVERSION_FILE), "r",
                  encoding="utf-8") as f:
            last = parse_update_date(f.read())
    except OSError:
        pass

    floor = baseline if last is None else max(baseline, last)
    return baseline, (floor + _dt.timedelta(days=1)).strftime("%Y.%m.%d")


class ModifyPipeline(_BasePipeline):
    """Patch modified assets into a copy of the original .fun file."""

    PLAN_KIND = "bof-write-2"       # the steps changed with PAD-2730: their kept times start over
    PLAN_BEFORE = WRITE_STEPS
    PLAN_PHASES = (
        ("Decrypting the update", 15, (0, 0.15)),
        ("Putting your files in", 20, (0.15, 0.78)),
        ("Packing the update", 25, (0.78, 0.99)),
        ("Tidying up", 5, (0.99, 1)),
    )

    #: PAD-2770: a core.lay_over.LayOver when the changes are for the emulator: nothing is packed
    lay_over = None

    def __init__(self, original_fun, assets_dir, output_fun_path, game_key,
                 executor, log_cb, phase_cb, progress_cb, done_cb,
                 version_date_override=None, loop_names=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.original_fun = original_fun
        self.assets_dir = assets_dir
        self.output_fun_path = output_fun_path
        self.game_key = game_key
        self.executor = executor
        # Source filenames (basenames) of replaced audio the user marked
        # "Loop" on the Replace Audio tab — the inverse converter adds
        # resource-level forward looping to each so a short music clip loops to
        # fill its mode instead of going silent (Dune plays these stems once).
        self.loop_names = frozenset(loop_names or ())
        # Optional explicit "YYYY.MM.DD" the user typed in the Write tab's
        # version field (Auto unchecked).  None => auto-climb.  Used to
        # force-install, e.g. stamping official code above a higher-dated mod.
        self.version_date_override = version_date_override
        # PAD-2140: {"settings": {row: value}, "high_scores": {label: {...}}}
        # from the Default Settings tab (app._hand_default_settings)
        self.default_settings = None
        self._modes_said = ""      # the finish message's line about the modes

    def _remote_buttons(self):
        """PAD-2373: Labyrinth's Remote buttons, into the files the remote access setting puts in the update."""
        from ...core import staged_modes, title_buttons
        from . import custom_modes as CM
        scratch = pad_temp.mkdtemp(prefix="pad_bof_buttons_")
        try:
            files = title_buttons.remote_files(
                "bof_modes", CM, staged_modes.label_for(CM, self.original_fun, self.assets_dir), self.assets_dir,
                scratch, log=self._log)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        if self._remote is not None:
            self._remote["files"] = files

    def _modes_label(self):
        """The title whose custom modes this Write carries, or "", with the project's clips and sounds brought into
        its folder."""
        from ...core import staged_modes
        from .. import mode_extras
        from . import custom_modes as CM
        label = staged_modes.label_for(CM, self.original_fun, self.assets_dir)
        mode_extras.sync("bof", label, self.assets_dir, log=self._log)
        return label

    def _modes_for_pack(self, binary_wsl):
        """PAD-2498: the custom modes that go inside the game program (Dune, Winchester): ``{pack path: bytes}``,
        ``{}`` when there are none but the update picked has some of an earlier build's to take out, or None when the
        program's own are left as they are."""
        from ...core import staged_modes
        from . import custom_modes as CM
        self._modes_said = ""
        label = self._modes_label()
        if CM.route(label) != "update":
            return None
        if staged_modes.anything(CM, label):
            scratch = pad_temp.mkdtemp(prefix="pad_bof_modes_")
            try:
                if not self._detect_pck_directory(binary_wsl):
                    raise ValueError("this build of the game has no file list PAD can add to")
                folder = staged_modes.pack_folder(CM, label, scratch, log=self._log, project=self.assets_dir, **staged_modes.word_timing(self))
                adds = CM.pack_adds(label, scratch, folder=folder)
                what = staged_modes.carries(CM, label)
                self._log("From the Modes tab, into this update: %s." % what, "success")
                self._modes_said = "\n\nThe update carries %s." % what
                return adds
            except Exception as e:                      # noqa: BLE001 - the rest of the update still goes
                said = "Your custom modes were left out: %s" % e
                self._log(said, "warning")
                self._modes_said = "\n\n" + said
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        try:
            self.executor.run(f"LC_ALL=C grep -qaF 'PADBOOT: no custom modes' {binary_wsl!r}", timeout=600)
        except CommandError:
            return None
        return {}

    def _modes_folder(self):
        """PAD-2359: the title's custom modes, checked, in a folder beside the update, for a game that takes them only
        from a Multi-boot card (Labyrinth).  -> the finish message's lines about them, or "".  On the other games they
        are in the update already (:meth:`_modes_for_pack`), and this says so."""
        from ...core import staged_modes
        from . import custom_modes as CM
        label = self._modes_label()
        if CM.route(label) == "update":
            return self._modes_said
        if not label or not staged_modes.anything(CM, label):
            return ""
        out = CM.default_out(label, os.path.dirname(os.path.abspath(self.output_fun_path)))
        scratch = pad_temp.mkdtemp(prefix="pad_bof_modes_")
        try:
            CM.build(label, out, lambda m, lv="info": self._log("  " + m, lv),
                     folder=staged_modes.pack_folder(CM, label, scratch, log=self._log, project=self.assets_dir, **staged_modes.word_timing(self)))
        except Exception as e:                          # noqa: BLE001 - the update itself is fine
            said = "Your custom modes were left out: %s" % e
            self._log(said, "warning")
            return "\n\n" + said
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return ("\n\nFor a Multi-boot card: %s, in this folder:\n%s\n"
                "The update cannot carry them. Pick that folder as Custom modes on the Multi-boot tab and write "
                "the card." % (staged_modes.carries(CM, label), out))

    def _wants_defaults(self):
        ds = self.default_settings or {}
        return bool(ds.get("settings") or ds.get("high_scores"))

    def _bake_defaults(self, local_binary):
        """PAD-2140: ``{pck path: bytes}`` carrying the Default Settings
        tab's factory settings and high-score names (the game's settings
        and data scripts, plugins/bof/settings.py)."""
        if not self._wants_defaults():
            return {}
        from . import settings as bof_settings
        from .gdc_tokens import GdcError
        ds = self.default_settings
        self._log("Writing the default settings and high scores...", "info")
        try:
            _n, files = bof_settings.bake(
                local_binary, ds.get("settings") or {},
                ds.get("high_scores") or {}, self._log)
        except (GdcError, ValueError, OSError) as e:
            self._log("  ! Couldn't write the default settings (%s); the "
                      "build keeps the game's own." % e, "warning")
            self.default_settings = None    # not in this build (app._on_done)
            return {}
        return files

    # ------------------------------------------------------------------
    # BOF May 2026+ custom-format detection + native packer
    # ------------------------------------------------------------------

    def _detect_may_format(self, binary_wsl):
        """Sniff a binary's PCK header (via the executor) to decide if
        this is BOF's May 2026+ custom format that needs our native
        packer instead of GDRE Tools."""
        import base64 as _b64
        import struct as _struct
        try:
            trailer_b64 = self.executor.run(
                f"tail -c 12 {binary_wsl!r} | base64",
                timeout=30,
            ).strip()
            trailer = _b64.b64decode(trailer_b64)
            if len(trailer) != 12 or trailer[8:12] not in (b"GDPC", b"GBOF"):
                return False
            pck_size = _struct.unpack("<Q", trailer[:8])[0]
            # Grab the first 200 bytes of the PCK section.  tail+head pipe
            # is portable across macOS / Linux without needing dd seeks.
            pck_head_b64 = self.executor.run(
                f"tail -c $(({pck_size} + 12)) {binary_wsl!r} | "
                f"head -c 200 | base64",
                timeout=30,
            ).strip()
            pck_head = _b64.b64decode(pck_head_b64)
            # is_may_format checks magic GDPC, but BOF binaries may still
            # have GBOF here; normalise before checking.
            if pck_head[:4] == b"GBOF":
                pck_head = b"GDPC" + pck_head[4:]
            from .may_extractor import is_may_format
            return is_may_format(pck_head)
        except Exception:
            return False

    def _detect_pck_directory(self, binary_wsl):
        """True when the binary's PCK carries a Godot 4 file directory
        (format v3 at ``dir_offset``, or format v2 right after the header
        with a non-zero ``file_count``) - the header the extract's
        :func:`pick_pck_unpacker`
        keys on, sniffed through the executor the way
        :meth:`_detect_may_format` does.  Such a pack is repacked natively
        (``may_packer`` -> ``pck_directory.rewrite``), so a current
        Labyrinth build Writes on a Mac without GDRE Tools too."""
        import base64 as _b64
        import struct as _struct
        try:
            trailer_b64 = self.executor.run(
                f"tail -c 12 {binary_wsl!r} | base64", timeout=30).strip()
            trailer = _b64.b64decode(trailer_b64)
            if len(trailer) != 12 or trailer[8:12] not in (b"GDPC", b"GBOF", b"RHBP"):     # RHBP: Bon Jovi
                return False
            pck_size = _struct.unpack("<Q", trailer[:8])[0]
            if pck_size < 104:
                return False
            hdr_b64 = self.executor.run(
                f"tail -c $(({pck_size} + 12)) {binary_wsl!r} | "
                f"head -c 104 | base64", timeout=30).strip()
            hdr = _b64.b64decode(hdr_b64)
            if len(hdr) < 104 or hdr[:4] not in (b"GDPC", b"GBOF", b"RHBP"):
                return False
            version = _struct.unpack("<I", hdr[4:8])[0]
            if version == 2:
                # Godot 4.0-4.4 (Labyrinth, PAD-223): u32 file_count at 96.
                return _struct.unpack("<I", hdr[96:100])[0] > 0
            if version < 3:
                return False
            dir_off = _struct.unpack("<Q", hdr[32:40])[0]
            return 0 < dir_off < pck_size
        except Exception:
            return False

    def _bump_update_version(self, tmp_dir_wsl):
        """Advance the update-version date inside the extracted .fun so the
        game treats this build as *newer* code and actually applies it.

        The running game reads the ``YYYY.MM.DD`` on line 2 of
        ``updated_bash_profile`` / ``updated_updatecode`` (the line after
        "Godot Code looks for the date on the next line") and only installs
        the .fun when that date is newer than what's already running.  We
        re-tar those files unchanged otherwise, so a mod of the current code
        would ship the current date and the game would just log "no new
        code" and skip it.

        Two modes:

        * **Explicit** (``version_date_override`` set — the user typed a date
          in the Write tab with Auto unchecked): stamp exactly that date.
          This is the escape hatch for force-installing, e.g. putting
          official code that's dated *older* than an installed mod back on
          the machine by stamping it above the mod.
        * **Auto** (default): ``new = max(embedded_dates, last_emitted) + 1``.
          Climbing from the embedded baseline (not "today") keeps the mod
          version-adjacent to stock, so any genuine future BOF release still
          out-dates it and installs over the top — the machine is never
          locked out of official code.  The last date we emitted is tracked
          in ``assets_dir/.bof_modversion`` so successive rebuilds from the
          same folder keep climbing instead of reproducing the same date
          (which the game would reject as "not newer").

        The arithmetic is done in Python — the executor's ``date`` is GNU on
        WSL/Linux but BSD on macOS, and ``date -d '+1 day'`` isn't portable.
        The in-place edit uses ``sed -i.bak`` (+ rm of the backup): bare
        ``sed -i '<script>'`` is GNU-only — BSD sed takes the next argument
        as the backup extension, swallows the script, and then chokes
        parsing the *file path* as a script ("undefined label").
        """
        import datetime as _dt

        # Highest embedded date across the two files = the stock baseline.
        baseline = None
        present = []  # (fname, exec_path) for files that actually exist
        for fname in _UPDATE_VERSION_FILES:
            path = f"{tmp_dir_wsl}/{fname}"
            try:
                line2 = self.executor.run(
                    f"sed -n '2p' {path!r}", timeout=15).strip()
            except CommandError:
                continue  # file absent in this code variant — skip quietly
            embedded = parse_update_date(line2)
            if embedded is None:
                self._log(
                    f"  {fname}: no version date on line 2 — left as-is.",
                    "info")
                continue
            present.append((fname, path))
            baseline = embedded if baseline is None else max(baseline, embedded)

        if baseline is None:
            self._log(
                "  No update-version date found — nothing to bump.", "info")
            return

        override = parse_update_date(self.version_date_override)
        if self.version_date_override and override is None:
            self._log(
                f"  Ignoring invalid version date "
                f"{self.version_date_override!r} — falling back to auto.",
                "error")

        if override is not None:
            new_date = override
            self._log(
                f"  Using explicit update version {override.strftime('%Y.%m.%d')}"
                f" (stock baseline {baseline.strftime('%Y.%m.%d')}).", "info")
        else:
            # Climb one day past whichever is later: the stock baseline or
            # the last date we emitted for this folder (across rebuilds).
            last_emitted = self._read_last_modversion()
            floor = (baseline if last_emitted is None
                     else max(baseline, last_emitted))
            new_date = floor + _dt.timedelta(days=1)
        new_str = new_date.strftime("%Y.%m.%d")

        for fname, path in present:
            # Replace line 2 wholesale, preserving the original "# <date> "
            # shape (trailing space) the BOF template uses.
            try:
                bak = f"{path}.bak"
                self.executor.run(
                    f"sed -i.bak '2s|.*|# {new_str} |' {path!r} "
                    f"&& rm -f {bak!r}", timeout=15)
            except CommandError as e:
                self._log(
                    f"  Warning: could not bump version in {fname}: "
                    f"{e.output}", "error")
                continue
            self._log(f"  {fname}: update version -> {new_str}", "info")

        self._write_last_modversion(new_str)
        if override is None:
            self._log(
                f"  (stock baseline {baseline.strftime('%Y.%m.%d')}; this "
                f"build is {new_str} — any later official BOF release still "
                f"supersedes it.)", "info")

    def _read_last_modversion(self):
        """Return the last update-version date emitted for this assets
        folder, or None.  Stored host-side (not via the executor) since
        ``assets_dir`` is a plain host path."""
        try:
            marker = os.path.join(self.assets_dir, MODVERSION_FILE)
            with open(marker, "r", encoding="utf-8") as f:
                return parse_update_date(f.read())
        except OSError:
            return None

    def _write_last_modversion(self, date_str):
        try:
            marker = os.path.join(self.assets_dir, MODVERSION_FILE)
            with open(marker, "w", encoding="utf-8") as f:
                f.write(date_str + "\n")
        except OSError:
            pass  # best-effort; iteration still works if installs advance it

    def _godot_project_todo(self):
        """PAD-2125: ``{program: (project, engine, items)}`` for the Godot
        editor project's files changed since Extract (``{}`` for none)."""
        from . import godot_project as GPJ
        if not os.path.isdir(os.path.join(self.assets_dir, GPJ.PROJECT_DIR)):
            return {}
        return GPJ.changed(self.assets_dir, _read_baseline(self.assets_dir),
                           self._log)

    def _may_pack_binary(self, binary_wsl, pck_dir, changed_pck,
                         project_todo=None, modes=None):
        """Use our native may_packer to replace the modified files
        directly inside a BOF May 2026+ binary.

        The program is changed where it lies when this app can read it
        there and the pack lists its files (every current game); otherwise
        it is copied out, written again in full and copied back.
        """
        from .may_packer import pack_pck

        self._check_cancel()
        self._bp(0, 100, "Reading the game program...")
        if self._pack_in_place(binary_wsl, pck_dir, changed_pck,
                               project_todo, modes):
            return

        # Read the original binary out of the executor's /tmp.  On
        # Windows this is via WSL's /mnt/c bridge; on macOS the path
        # is local.  Either way, we copy to a Windows-side temp file
        # for the packer.
        local_tmp_in = tempfile.NamedTemporaryFile(
            prefix="pad_bof_", delete=False, suffix=".x86_64").name
        local_tmp_out = tempfile.NamedTemporaryFile(
            prefix="pad_bof_", delete=False, suffix=".x86_64").name
        try:
            self._check_cancel()
            # cp via executor — fastest path on macOS, acceptable on WSL.
            # A shell `cp` gives no byte feedback; report a definite banded
            # value (the band floor) rather than flipping to an
            # indeterminate "marching" animation that looks like a reset.
            self._bp(0, 100, "Preparing binary for packing...")
            in_local_wsl = self.executor.to_exec_path(local_tmp_in)
            self.executor.run(
                f"cp {binary_wsl!r} {in_local_wsl!r}",
                timeout=600,
            )
            self._check_cancel()
            self._log(
                f"Packing {len(changed_pck)} file(s) into binary (native)...",
                "info")

            baked, project = self._pack_extras(local_tmp_in, binary_wsl,
                                               project_todo)
            # Forward the packer's byte-level progress to the GUI (banded)
            # so the native pack shows a moving, monotonic bar instead of
            # sitting frozen at 0% for the whole multi-minute rebuild.
            stats = pack_pck(local_tmp_in, pck_dir, local_tmp_out,
                             log_cb=self._packer_log,
                             cancel_cb=lambda: self._cancelled,
                             progress_cb=self._bp,
                             changed_pck=changed_pck, extra=baked,
                             project=project, modes=modes)
            self._check_cancel()
            self._say_packed(stats)
            # Copy back into the executor's path
            self._bp(100, 100, "Finalizing binary...")
            out_local_wsl = self.executor.to_exec_path(local_tmp_out)
            self.executor.run(
                f"cp {out_local_wsl!r} {binary_wsl!r} && "
                f"chmod +x {binary_wsl!r}",
                timeout=600,
            )
        finally:
            for p in (local_tmp_in, local_tmp_out):
                try:
                    os.remove(p)
                except OSError:
                    pass

    def _packer_log(self, msg, sev="info"):
        """The packer's log lines, each a place a Cancel is heard: without
        it the user waits for the next phase boundary."""
        self._check_cancel()
        self._log(msg, sev)

    def _say_packed(self, stats):
        self._log(
            f"  Replaced {stats['files_replaced']} files "
            f"({stats['new_pck_size']} bytes PCK, "
            f"{stats['new_binary_size']} bytes binary).",
            "info")

    def _pack_extras(self, program, binary_wsl, project_todo):
        """``(baked, project)`` for the packer, built from the game program
        *program*: the Default Settings tab's files and the Godot project's
        (None for none)."""
        baked = self._bake_defaults(program)
        if not project_todo:
            return baked, None
        from . import godot_project as GPJ
        work = pad_temp.mkdtemp(prefix="pad_bof_godot_")
        try:
            project = GPJ.build(program, project_todo, work,
                                self._packer_log,
                                cancel=lambda: self._cancelled,
                                name=os.path.basename(binary_wsl))
        except Exception as e:                            # noqa: BLE001
            raise PipelineError("Patch",
                f"The Godot project's changes can't go into the "
                f"game: {e}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if project is None:
            self._check_cancel()
            raise PipelineError("Patch",
                "The Godot project's changes can't go into the game.")
        return baked, project

    def _pack_in_place(self, binary_wsl, pck_dir, changed_pck, project_todo,
                       modes):
        """PAD-2730: the program changed where it lies.  Only the parts that
        move are written, and nothing goes to the Windows drive and back.
        False, with the program untouched, when it can't be done here."""
        from .may_packer import pack_pck
        view = self.executor.local_view(binary_wsl)
        if not view:
            return False
        baked, project = self._pack_extras(view, binary_wsl, project_todo)
        self._log(f"Packing {len(changed_pck)} file(s) into binary "
                  f"(in place)...", "info")
        try:
            old_size = os.path.getsize(view)
            stats = pack_pck(view, pck_dir, None, log_cb=self._packer_log,
                             cancel_cb=lambda: self._cancelled,
                             changed_pck=changed_pck, extra=baked,
                             project=project, modes=modes, plan_only=True)
        except OSError:
            self._check_cancel()
            return False
        if stats is None:
            return False
        self._check_cancel()
        work = pad_temp.mkdtemp(prefix="pad_bof_splice_")
        try:
            if not self._splice(view, binary_wsl, stats.pop("pieces"),
                                old_size, work):
                return False
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self._say_packed(stats)
        return True

    def _splice(self, view, binary_wsl, pieces, old_size, work):
        """Run tools/bof_emu/splice.py on the program: in this app where the
        file is its own to write (Mac, Linux), else beside the file."""
        from . import splice_tool
        desc = "Putting your files in the game program..."
        tool = splice_tool.path()
        if not os.path.isfile(tool):
            return False
        plan, blob = splice_tool.write_plan(pieces, old_size, work)
        began = False

        def heard(line):
            nonlocal began
            if line.strip() == splice_tool.STARTED:
                began = True
            m = re.search(r"Completed:\s*(\d+)%", line)
            if m:
                self._bp(int(m.group(1)), 100, desc)

        mode = f"chmod +x {binary_wsl!r}"
        try:
            if _platform() != "win32" and os.access(view, os.W_OK):
                splice_tool.apply(view, plan, blob, heard,
                                  lambda: self._cancelled)
                self._check_cancel()
                self.executor.run(mode, timeout=30)
                return True
            cmd = " ".join(shlex.quote(w) for w in (
                "python3", self.executor.to_exec_path(tool), binary_wsl,
                self.executor.to_exec_path(plan),
                self.executor.to_exec_path(blob)))
            for line in self.executor.stream(f"{cmd} 2>&1 && {mode}",
                                             timeout=TAR_PACK_TIMEOUT):
                if self._cancelled:
                    self.executor.kill()
                    self._check_cancel()
                heard(line)
            return True
        except PipelineError:
            raise
        except Exception as e:                            # noqa: BLE001
            self._check_cancel()
            if not began:
                return False           # the program is as it was
            raise PipelineError("Patch",
                "Putting your files in the game program failed:\n"
                + (getattr(e, "output", "") or str(e)))

    # ------------------------------------------------------------------
    # Asset reimport helpers
    # ------------------------------------------------------------------

    def _reimport_assets(self, changed_pck, pck_dir, pck_dir_wsl):
        """For changed source files with .import sidecars, regenerate the
        imported version and return additional relative paths to patch."""
        _IMPORTABLE = (".wav", ".ogg", ".png", ".jpg", ".jpeg")
        audio_jobs = []    # (rel_source, dest_rel, ext)
        texture_jobs = []  # (rel_source, dest_rel)
        script_jobs = []   # rel_source paths for .gd files

        for rel in changed_pck:
            lower = rel.lower()
            # GDScript: .gd → .gdc in .autoconverted/
            if lower.endswith(".gd"):
                gdc_rel = ".autoconverted/" + rel + "c"  # e.g. .autoconverted/scripts/main.gdc
                gdc_abs = os.path.join(pck_dir, gdc_rel)
                if os.path.isfile(gdc_abs):
                    script_jobs.append(rel)
                continue
            if not any(lower.endswith(ext) for ext in _IMPORTABLE):
                continue
            import_file = os.path.join(pck_dir, rel + ".import")
            dest_rel = _parse_import_remap(import_file)
            if not dest_rel:
                continue
            # Verify original imported file exists (we need its header for textures)
            dest_abs = os.path.join(pck_dir, dest_rel)
            if not os.path.isfile(dest_abs):
                self._log(f"  Warning: imported file missing: {dest_rel}", "error")
                continue
            if lower.endswith((".wav", ".ogg")):
                audio_jobs.append((rel, dest_rel, "wav" if lower.endswith(".wav") else "ogg"))
            else:
                texture_jobs.append((rel, dest_rel))

        extra = []
        if audio_jobs:
            self._reimport_audio(audio_jobs, pck_dir, pck_dir_wsl)
            extra.extend(d for _, d, _ in audio_jobs)
        if texture_jobs:
            self._reimport_textures(texture_jobs, pck_dir, pck_dir_wsl)
            extra.extend(d for _, d in texture_jobs)
        if script_jobs:
            compiled = self._recompile_scripts(script_jobs, pck_dir, pck_dir_wsl)
            extra.extend(compiled)
        return extra

    @staticmethod
    def _wav_to_sample(wav_path, sample_path):
        """Convert WAV to Godot AudioStreamWAV .sample (RSRC binary format).

        Pure Python — no Godot binary needed.  Produces byte-identical output
        to Godot 4.4's ResourceSaver for uncompressed 8/16-bit PCM WAV files.
        """
        import wave as _wave

        with _wave.open(wav_path, "rb") as w:
            channels = w.getnchannels()
            sample_rate = w.getframerate()
            sample_width = w.getsampwidth()
            pcm = w.readframes(w.getnframes())

        godot_fmt = 1 if sample_width == 2 else 0  # 0=8bit, 1=16bit
        stereo = 1 if channels == 2 else 0

        # --- RSRC header (334 bytes) ---
        # Reverse-engineered from Godot 4.4.1 ResourceSaver output.
        # This is the fixed preamble for every AudioStreamWAV resource.
        # Exact 334-byte RSRC header for AudioStreamWAV, extracted from
        # Godot 4.4.1 ResourceSaver output.  Everything before the PCM
        # data length field.
        import base64 as _b64
        _HEADER = _b64.b64decode(
            "UlNSQwAAAAAAAAAABAAAAAQAAAAGAAAADwAAAEF1ZGlvU3RyZWFtV0FWAAAA"
            "AAAAAAAAAwAAAP//////////AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
            "AAAAAAAAAAAAAAAAAAAAAAAKAAAAGAAAAHJlc291cmNlX2xvY2FsX3RvX3Nj"
            "ZW5lAA4AAAByZXNvdXJjZV9uYW1lAAUAAABkYXRhAAcAAABmb3JtYXQACgAA"
            "AGxvb3BfbW9kZQALAAAAbG9vcF9iZWdpbgAJAAAAbG9vcF9lbmQACQAAAG1p"
            "eF9yYXRlAAcAAABzdGVyZW8ABwAAAHNjcmlwdAAAAAAAAQAAAB0AAABsb2Nh"
            "bDovL0F1ZGlvU3RyZWFtV0FWX2JnaThmAC8BAAAAAAAADwAAAEF1ZGlvU3Ry"
            "ZWFtV0FWAAUAAAACAAAAHwAAAA=="
        )

        # --- Trailer (48 bytes): properties after PCM data ---
        # format(int) + mix_rate(int) + stereo(bool) + script(nil) + sentinel
        trailer = bytearray(48)
        struct.pack_into("<III", trailer, 0, 3, 3, godot_fmt)     # format
        struct.pack_into("<III", trailer, 12, 7, 3, sample_rate)  # mix_rate
        struct.pack_into("<III", trailer, 24, 8, 2, stereo)       # stereo
        # script(nil) + RSRC sentinel
        struct.pack_into("<II", trailer, 36, 9, 1)
        trailer[44:48] = b"RSRC"

        header = _HEADER
        with open(sample_path, "wb") as f:
            f.write(header)
            f.write(struct.pack("<I", len(pcm)))
            f.write(pcm)
            f.write(trailer)

    @staticmethod
    def _ogg_to_oggvorbisstr(ogg_path, output_path):
        """Convert OGG Vorbis to Godot 4 AudioStreamOggVorbis .oggvorbisstr.

        Pure Python — no Godot binary needed.  Builds a valid RSRC binary
        resource containing an OggPacketSequence sub-resource (with the
        raw vorbis packets, granule positions and sample rate) and an
        AudioStreamOggVorbis sub-resource that references it.
        """
        import base64 as _b64

        ogg_data = open(ogg_path, "rb").read()

        # ── Parse OGG pages ─────────────────────────────────────────
        pages = []          # list of (granule, [packet_bytes, ...])
        pos = 0
        carry = b""         # partial packet carried from previous page
        while pos + 27 <= len(ogg_data):
            if ogg_data[pos:pos + 4] != b"OggS":
                break
            header_type = ogg_data[pos + 5]
            continued = bool(header_type & 0x01)
            granule = struct.unpack_from("<q", ogg_data, pos + 6)[0]
            num_segments = ogg_data[pos + 26]
            seg_table = ogg_data[pos + 27:pos + 27 + num_segments]
            data_start = pos + 27 + num_segments
            total_data = sum(seg_table)

            packets = []
            buf = carry if continued else b""
            if continued and not carry:
                buf = b""  # discard if we have nothing to continue
            elif not continued and carry:
                # Previous page ended mid-packet but this page doesn't
                # continue — discard the partial data (shouldn't happen
                # in well-formed files).
                carry = b""

            seg_offset = data_start
            for seg_size in seg_table:
                buf += ogg_data[seg_offset:seg_offset + seg_size]
                seg_offset += seg_size
                if seg_size < 255:
                    packets.append(buf)
                    buf = b""

            carry = buf  # non-empty if last segment was 255
            pages.append((granule, packets))
            pos = data_start + total_data

        if not pages:
            raise ValueError("No OGG pages found in " + ogg_path)

        # ── Extract sample rate from Vorbis identification header ───
        first_pkt = pages[0][1][0] if pages[0][1] else b""
        if len(first_pkt) < 16 or first_pkt[1:7] != b"vorbis":
            raise ValueError("First OGG packet is not a Vorbis ID header")
        sample_rate = struct.unpack_from("<I", first_pkt, 12)[0]

        # ── Helper: pad length for binary variant encoding ──────────
        def _pad(n):
            """Bytes needed to pad *n* data bytes to a 4-byte boundary."""
            extra = 4 - (n % 4)
            return extra if extra < 4 else 0

        # ── Build packet_data variant (Array[Array[PackedByteArray]])
        VTYPE_ARRAY = 0x1E
        VTYPE_PBA = 0x1F

        pkt_buf = bytearray()
        pkt_buf += struct.pack("<I", len(pages))        # outer array count
        for _granule, pkts in pages:
            pkt_buf += struct.pack("<II", VTYPE_ARRAY, len(pkts))
            for p in pkts:
                pkt_buf += struct.pack("<II", VTYPE_PBA, len(p))
                pkt_buf += p
                pkt_buf += b"\x00" * _pad(len(p))

        # ── Build granule_positions variant (PackedInt64Array) ──────
        VTYPE_PACKED_INT64 = 0x30
        gran_buf = bytearray()
        gran_buf += struct.pack("<I", len(pages))
        for g, _pkts in pages:
            gran_buf += struct.pack("<q", g)

        # ── Build OggPacketSequence sub-resource ────────────────────
        oggpkt_type = b"OggPacketSequence\x00"  # 18 bytes
        oggpkt_nprops = 4  # packet_data, granule_positions, sampling_rate, script

        oggpkt = bytearray()
        oggpkt += struct.pack("<I", len(oggpkt_type))
        oggpkt += oggpkt_type
        oggpkt += struct.pack("<I", oggpkt_nprops)
        # prop 0: packet_data (string index 2), Array
        oggpkt += struct.pack("<II", 2, VTYPE_ARRAY)
        oggpkt += pkt_buf
        # prop 1: granule_positions (string index 3), PackedInt64Array
        oggpkt += struct.pack("<II", 3, VTYPE_PACKED_INT64)
        oggpkt += gran_buf
        # prop 2: sampling_rate (string index 4), float
        oggpkt += struct.pack("<IIf", 4, 4, float(sample_rate))
        # prop 3: script (string index 5), nil
        oggpkt += struct.pack("<II", 5, 1)

        # ── Build AudioStreamOggVorbis sub-resource ─────────────────
        asov_type = b"AudioStreamOggVorbis\x00"  # 21 bytes
        asov = bytearray()
        asov += struct.pack("<I", len(asov_type))
        asov += asov_type
        asov += struct.pack("<I", 2)                # num_props = 2
        # prop 0: packet_sequence (idx 6), Object internal ref, index 0
        asov += struct.pack("<IIII", 6, 0x18, 2, 0)
        # prop 1: script (idx 5), nil
        asov += struct.pack("<II", 5, 1)
        # RSRC sentinel
        asov += b"RSRC"

        # ── Build RSRC header ───────────────────────────────────────
        # Pre-string-table preamble (always the same for OGG resources).
        _PRE = _b64.b64decode(
            "UlNSQwAAAAAAAAAABAAAAAQAAAAGAAAAFQAAAEF1ZGlvU3Ry"
            "ZWFtT2dnVm9yYmlzAAAAAAAAAAAAAwAAAP//////////AAAA"
            "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        )
        # String table (12 entries, always the same property names).
        _STRINGS = _b64.b64decode(
            "DAAAABgAAAByZXNvdXJjZV9sb2NhbF90b19zY2VuZQAOAAAA"
            "cmVzb3VyY2VfbmFtZQAMAAAAcGFja2V0X2RhdGEAEgAAAGdy"
            "YW51bGVfcG9zaXRpb25zAA4AAABzYW1wbGluZ19yYXRlAAcA"
            "AABzY3JpcHQAEAAAAHBhY2tldF9zZXF1ZW5jZQAEAAAAYnBt"
            "AAsAAABiZWF0X2NvdW50AAoAAABiYXJfYmVhdHMABQAAAGxv"
            "b3AADAAAAGxvb3Bfb2Zmc2V0AA=="
        )

        # Internal resource paths (use short fixed names)
        int_path_0 = b"local://OggPacketSequence_1\x00"  # 27 bytes
        int_path_1 = b"local://AudioStreamOggVorbis_1\x00"  # 31 bytes

        # Compute internal resource offsets
        res_table = bytearray()
        res_table += struct.pack("<I", 0)  # external resource count
        res_table += struct.pack("<I", 2)  # internal resource count
        # Entry 0: OggPacketSequence
        header_size_before_res0 = (
            len(_PRE) + len(_STRINGS) + 4 + 4  # ext_count + int_count
            + 4 + len(int_path_0) + 8           # entry 0
            + 4 + len(int_path_1) + 8           # entry 1
        )
        res0_offset = header_size_before_res0
        res1_offset = res0_offset + len(oggpkt)
        res_table += struct.pack("<I", len(int_path_0))
        res_table += int_path_0
        res_table += struct.pack("<Q", res0_offset)
        res_table += struct.pack("<I", len(int_path_1))
        res_table += int_path_1
        res_table += struct.pack("<Q", res1_offset)

        # ── Write output ────────────────────────────────────────────
        with open(output_path, "wb") as f:
            f.write(_PRE)
            f.write(_STRINGS)
            f.write(res_table)
            f.write(oggpkt)
            f.write(asov)

    def _reimport_audio(self, jobs, pck_dir, pck_dir_wsl):
        """Convert wav/ogg source files to Godot imported formats.

        WAV → .sample: pure Python (no external dependencies).
        OGG → .oggvorbisstr: pure Python (no external dependencies).
        """
        wav_jobs = [(s, d, e) for s, d, e in jobs if e == "wav"]
        ogg_jobs = [(s, d, e) for s, d, e in jobs if e == "ogg"]

        # --- WAV conversion (pure Python) ---
        if wav_jobs:
            self._log(f"  Converting {len(wav_jobs)} WAV file(s) to .sample...", "info")
            for rel_src, dest_rel, _ in wav_jobs:
                src_abs = os.path.join(pck_dir, rel_src)
                dest_abs = os.path.join(pck_dir, dest_rel)
                try:
                    self._wav_to_sample(src_abs, dest_abs)
                    self._log(f"    OK {dest_rel}", "success")
                except Exception as e:
                    self._log(f"    FAIL {rel_src}: {e}", "error")

        # --- OGG conversion (pure Python) ---
        if ogg_jobs:
            self._log(f"  Converting {len(ogg_jobs)} OGG file(s) to .oggvorbisstr...", "info")
            for rel_src, dest_rel, _ in ogg_jobs:
                src_abs = os.path.join(pck_dir, rel_src)
                dest_abs = os.path.join(pck_dir, dest_rel)
                try:
                    self._ogg_to_oggvorbisstr(src_abs, dest_abs)
                    self._log(f"    OK {dest_rel}", "success")
                except Exception as e:
                    self._log(f"    FAIL {rel_src}: {e}", "error")

        # Verify all converted files were actually written
        failed = set()
        for rel_src, dest_rel, ext in jobs:
            dest_abs = os.path.join(pck_dir, dest_rel)
            src_abs = os.path.join(pck_dir, rel_src)
            src_mtime = os.path.getmtime(src_abs)
            if not os.path.isfile(dest_abs) or os.path.getmtime(dest_abs) < src_mtime:
                self._log(f"    WARNING: reimport failed for {rel_src}", "error")
                failed.add(dest_rel)
        jobs[:] = [(s, d, e) for s, d, e in jobs if d not in failed]

    def _recompile_scripts(self, gd_rels, pck_dir, pck_dir_wsl):
        """Recompile modified .gd scripts to .gdc bytecode using GDRE Tools.

        Returns list of additional relative paths (the .gdc files) to patch.
        """
        # Parse bytecode version from gdre_export.log
        export_log = os.path.join(pck_dir, "gdre_export.log")
        bytecode_ver = None
        if os.path.isfile(export_log):
            with open(export_log, "r", errors="replace") as f:
                for line in f:
                    if "Detected Bytecode Revision:" in line:
                        # e.g. "Detected Bytecode Revision: 4.5.0-stable (ebc36a7)"
                        bytecode_ver = line.split(":", 1)[1].strip().split()[0]
                        break
        if not bytecode_ver:
            self._log("  Warning: could not detect bytecode version from export log", "error")
            self._log("  Skipping script recompilation", "error")
            return []

        self._log(f"  Recompiling {len(gd_rels)} script(s) (bytecode {bytecode_ver})...",
                  "info")

        gdre_prefix = self._gdre_prefix()
        compiled = []
        tmp_out = f"/var/tmp/bof_{_RUN}_gdc_compile"

        for rel in gd_rels:
            src_wsl = f"{pck_dir_wsl}/{rel}"
            gdc_rel = ".autoconverted/" + rel + "c"
            gdc_abs = os.path.join(pck_dir, gdc_rel)

            try:
                self.executor.run(
                    f"rm -rf {tmp_out} && mkdir -p {tmp_out} && "
                    f"{gdre_prefix} "
                    f"--compile='{src_wsl}' "
                    f"--bytecode={bytecode_ver} "
                    f"--output={tmp_out} 2>&1",
                    timeout=60,
                )
                # Find the compiled .gdc
                gdc_name = os.path.basename(rel) + "c"
                tmp_gdc = f"{tmp_out}/{gdc_name}"
                # Copy to the pck directory
                gdc_wsl = self.executor.to_exec_path(gdc_abs)
                self.executor.run(
                    f"cp -f '{tmp_gdc}' '{gdc_wsl}'",
                    timeout=10,
                )
                self._log(f"    OK {gdc_rel}", "success")
                compiled.append(gdc_rel)
            except CommandError as e:
                self._log(f"    FAIL {rel}: {e.output}", "error")

        if compiled:
            # Clean up temp dir
            try:
                self.executor.run(f"rm -rf {tmp_out}", timeout=10)
            except Exception:
                pass

        return compiled

    def _reimport_textures(self, jobs, pck_dir, pck_dir_wsl):
        """Convert png/jpg source files to Godot .ctex using cwebp + GST2 header."""
        import base64 as _b64
        import struct as _struct

        self._log(f"  Reimporting {len(jobs)} texture(s)...", "info")
        for rel_src, dest_rel in jobs:
            dest_abs = os.path.join(pck_dir, dest_rel)

            # Read original ctex header (everything before the RIFF/WebP data)
            try:
                with open(dest_abs, "rb") as f:
                    orig_data = f.read()
                riff_offset = orig_data.find(b"RIFF")
                if riff_offset < 0:
                    self._log(f"    Skipping {rel_src}: ctex not WebP-based", "error")
                    continue
                header = bytearray(orig_data[:riff_offset])
            except Exception as e:
                self._log(f"    Skipping {rel_src}: {e}", "error")
                continue

            # Convert source image to WebP lossless, get size, assemble ctex
            src_wsl = f"{pck_dir_wsl}/{rel_src}"
            dest_wsl = self.executor.to_exec_path(dest_abs)
            tmp_webp = f"/var/tmp/bof_{_RUN}_tex.webp"
            header_b64 = _b64.b64encode(bytes(header)).decode()

            try:
                # cwebp convert + assemble in one shot
                self.executor.run(
                    f"cwebp -lossless -quiet '{src_wsl}' -o {tmp_webp} 2>&1",
                    timeout=60,
                )
                # Get WebP size and update the length field in the header
                webp_size = int(self.executor.run(
                    f"stat -f%z {tmp_webp} 2>/dev/null || stat -c%s {tmp_webp}",
                    timeout=5,
                ).strip())
                _struct.pack_into("<I", header, len(header) - 4, webp_size)
                header_b64 = _b64.b64encode(bytes(header)).decode()

                # Write header + WebP data to the imported ctex file
                self.executor.run(
                    f"echo {header_b64!r} | base64 -d > '{dest_wsl}' && "
                    f"cat {tmp_webp} >> '{dest_wsl}'",
                    timeout=30,
                )
                self._log(f"    OK {dest_rel}", "info")
            except CommandError as e:
                self._log(f"    Failed {rel_src}: {e.output}", "error")

    def _unpack_original(self, gpg_bin, passphrase, tmp_tar_wsl, tmp_dir_wsl):
        """The original .fun decrypted and unpacked into *tmp_dir_wsl*, and
        a copy kept for the next run before this one changes it."""
        fun_wsl = self.executor.to_exec_path(self.original_fun)
        self._log(f"Decrypting original {os.path.basename(self.original_fun)}...",
                  "info")
        self._bp(0, 100, "Decrypting original...")

        fun_size = os.path.getsize(self.original_fun)
        try:
            with self._poll_file_progress(tmp_tar_wsl, fun_size, "Decrypting..."):
                self.executor.run(
                    f"{gpg_bin} --batch --yes --passphrase={passphrase!r} "
                    f"--decrypt --output {tmp_tar_wsl!r} {fun_wsl!r} 2>&1",
                    timeout=GPG_DECRYPT_TIMEOUT,
                )
        except CommandError as e:
            if _gpg_absent_output(e.output):
                raise PipelineError("Decrypt", missing_gpg_text())
            raise PipelineError("Decrypt",
                f"GPG decryption failed:\n{e.output}\n\n"
                f"Check that the original .fun file is valid.")
        self._log("Original decrypted.", "success")

        # Extract tar to temp dir (preserves original structure).  The
        # untar gives no byte feedback, so band it 12→14 and let it land
        # at 14 on completion rather than freezing the bar at a low value.
        self._set_band(12, 14)
        self._bp(0, 100, "Extracting original...")
        try:
            self.executor.run(
                f"rm -rf {tmp_dir_wsl!r} && mkdir -p {tmp_dir_wsl!r} && "
                f"tar -xzf {tmp_tar_wsl!r} -C {tmp_dir_wsl!r} 2>&1",
                timeout=TAR_EXTRACT_TIMEOUT,
            )
        except CommandError as e:
            raise PipelineError("Decrypt",
                f"tar extract failed:\n{e.output}")
        self._stash_project(tmp_tar_wsl, tmp_dir_wsl)
        self._bp(100, 100, "Original extracted.")
        self._log("Original extracted to temp dir.", "success")
        self._check_cancel()
        self._drop_file(tmp_tar_wsl)
        self._set_band(14, 15)
        self._keep_game(self.original_fun, tmp_dir_wsl)

    def run(self):
        self.begin_plan()
        try:
            self._run()
        except PipelineError as e:
            self._clear_temp()
            self._done(False, e.message)
        except Exception as e:
            self._clear_temp()
            self._done(False, f"Unexpected error: {e}")

    def _clear_temp(self):
        """This run's own temp files off the Linux side: several GB."""
        paths, self._temp = getattr(self, "_temp", ()), ()
        if not paths:
            return
        try:
            self.executor.run(
                "rm -rf " + " ".join(repr(p) for p in paths)
                + " 2>/dev/null; true", timeout=120)
        except Exception:                                 # noqa: BLE001
            pass

    def _pack_update(self, tree, job, gpg_bin, passphrase, out_fun_wsl):
        """The unpacked update *tree* packed, encrypted and written to
        *out_fun_wsl* in one pass (:data:`_PACK_SCRIPT`).  *job*: a folder
        for its notes."""
        import base64 as _b64
        tail = self._project_tail()
        q = shlex.quote
        script = _PACK_SCRIPT
        for name, value in (
                ("TREE", tree), ("JOB", job), ("GPG", gpg_bin),
                ("PASS", passphrase), ("OUT", out_fun_wsl + ".part"),
                ("FINAL", out_fun_wsl),
                ("TAIL", self.executor.to_exec_path(tail) if tail else "")):
            script = script.replace(f"@{name}@", q(value))
        # as a file: wsl.exe's own shell would expand the script's $ first
        script = _b64.b64encode(script.encode("utf-8")).decode("ascii")
        desc = "Packing the update..."
        # the new file is as big as the one it is made from, give or take
        want = os.path.getsize(self.original_fun) + (
            os.path.getsize(tail) if tail else 0)
        failed, said = None, []
        try:
            for line in self.executor.stream(
                    f"rm -rf {job!r} && mkdir -p {job!r} && "
                    f"echo {script} | base64 -d > {job + '/pack.sh'!r} && "
                    f"bash {job + '/pack.sh'!r} 2>&1",
                    timeout=TAR_PACK_TIMEOUT):
                if self._cancelled:
                    self._stop_pack(job, out_fun_wsl + ".part")
                    self._check_cancel()
                if line.startswith("SIZE "):
                    size = int(line[5:].strip() or 0)
                    self._bp(min(size, want), want,
                             f"{desc} {min(100 * size // want, 99)}%")
                elif line.startswith("FAILED "):
                    failed = line[7:].strip()
                elif line.strip():
                    said.append(line)
        except CommandError:
            # the command can end with its pipe still running (its WSL
            # window was closed): nothing of it is left behind
            self._stop_pack(job, out_fun_wsl + ".part")
            self._check_cancel()
            raise PipelineError("Repack", "%s:\n%s" % (
                _PACK_FAILED.get(failed, "Packing the update failed"),
                "\n".join(said[-20:]) or "It was cut off before it was "
                "finished. Your last update is still there. Write again."))
        finally:
            if tail:
                os.remove(tail)
        self._bp(100, 100, "Update packed.")

    def _stop_pack(self, job, part):
        """A Cancel or a failure while packing: the whole pipe is stopped, and its half
        file goes.  Ending the command alone leaves tar, the gzip and gpg
        running on the Linux side."""
        stop = job + "/stop"
        try:
            self.executor.run(
                f"bash {stop!r}; "
                f"sleep 0.3; rm -f {part!r}", timeout=30)
        except Exception:                                 # noqa: BLE001
            pass
        self.executor.kill()

    def _take_disk_image(self, folder):
        """PAD-2770: Bon Jovi's game program into *folder*: the emulator's own copy of it, or out of the update."""
        from .custom_modes import tools_dir
        here = os.path.dirname(tools_dir())
        store, ddi, fun = (shlex.quote(self.executor.to_exec_path(p)) for p in (
            os.path.join(here, "bofstore.py"), os.path.join(here, "bofddi.py"), self.original_fun))
        self._log("Taking the game program...", "info")
        try:
            for line in self.executor.stream(
                    f"mkdir -p {folder!r} && kept=$(python3 {store} folder --fun {fun}) && "
                    f"if [ -f \"$kept/.complete\" ]; then cp \"$kept\"/*.x86_64 {folder!r}/; "
                    f"else python3 {ddi} unwrap {fun} {folder!r}; fi 2>&1", timeout=TAR_EXTRACT_TIMEOUT):
                if self._cancelled:
                    self.executor.kill()
                    self._check_cancel()
                m = re.match(r"progress (\d+)", line)
                if m:
                    self._bp(int(m.group(1)), 100, "Taking the game program...")
        except CommandError as e:
            raise PipelineError("Decrypt", f"The game program could not be read out of the update:\n{e.output}")

    def _hand_over(self, tree, binary, n_edits):
        """PAD-2770: the patched game in *tree* goes to the emulator as it is, in place of being packed.  Remote access
        and the version date are for the machine, so they are not in it."""
        lay = self.lay_over
        lay.changed = n_edits
        if lay.same_linux:
            lay.tree = tree
            self._temp = tuple(p for p in self._temp if p != tree)
            lay.at_end.append(lambda: self.executor.run(f"rm -rf {tree!r}", timeout=120))
        else:
            rel = os.path.basename(binary)
            to = os.path.join(lay.folder, rel)
            self.executor.run(f"cp {binary!r} {self.executor.to_exec_path(to)!r}", timeout=600)
            lay.put(rel, to, 0o755)
        self._done(True, "")

    def _run(self):
        # Fail fast if the chosen output path is an existing folder.  Otherwise
        # the whole repack runs and only dies when the finished update is put
        # there.
        lay = self.lay_over                 # PAD-2770: for the emulator, nothing is packed
        if lay is None and os.path.isdir(self.output_fun_path):
            raise PipelineError(
                "Setup",
                f"The output path is a folder, not a file:\n"
                f"{self.output_fun_path}\n\n"
                f"Choose a destination file name ending in .fun (for example "
                f"on the Desktop), not an existing folder.")
        game_info = GAME_DB[self.game_key]
        disk_image = game_info.get("container", "gpg") == "ddi"
        if disk_image and lay is None:
            # Bon Jovi: building an installable update is not possible yet.
            # The .fun is a signed systemd disk image (GPT + dm-verity +
            # vendor signature); re-signing it needs information we can only
            # get from a physical machine (see the Write tab help).  Extraction
            # works; this build step is what is blocked, so edits can't be
            # applied yet.
            raise PipelineError(
                "Build",
                "Building an installable Bon Jovi update isn't supported yet.\n\n"
                "Bon Jovi ships as a signed disk image, and rebuilding it needs "
                "details we can only get from a physical machine, so changes to "
                "its assets can't be applied yet. You can still extract its "
                "assets to view or reuse. If you own a Bon Jovi machine and "
                "want to help unlock image building, see the Write tab for what "
                "we need.")
        passphrase = game_info.get("passphrase")
        game_key = self.game_key
        # PAD-2157: the project's Remote access choice rides the update (plugins/bof/remote_access.py)
        from . import remote_access as bof_remote
        try:
            self._remote = None if lay is not None else bof_remote.usable(
                game_key, bof_remote.config_for(self.assets_dir), self._log)
        except bof_remote.RemoteAccessError as e:
            raise PipelineError("Setup", str(e))
        if lay is None and game_key == "labyrinth":      # parity: Dune's and Winchester's update carries the modes, buttons with them
            self._remote_buttons()
        gpg_bin = None if disk_image else self._resolve_gpg()
        if not gpg_bin and not disk_image:
            raise PipelineError("Decrypt", missing_gpg_text())
        if gpg_bin:
            self._log(f"Using gpg: {gpg_bin}", "info")

        out_fun_wsl = self.executor.to_exec_path(self.output_fun_path)
        tmp_tar_wsl = _wsl_tmp(game_key, "_mod.tar.gz")
        tmp_dir_wsl = _wsl_tmp(game_key, "_repack")
        job_wsl = tmp_dir_wsl + ".job"
        self._temp = (tmp_tar_wsl, tmp_dir_wsl, job_wsl)

        # Phase 0 — Decrypt original .fun → tar.gz → extract to temp dir.
        # Banded progress (0→100 across all 4 phases, never resetting):
        # Decrypt+Extract own 0–15%.
        self._set_phase(0)
        self._set_band(0, 12)
        if disk_image:
            self._take_disk_image(tmp_dir_wsl)
        elif not self._take_kept_game(self.original_fun, tmp_dir_wsl):
            self._unpack_original(gpg_bin, passphrase, tmp_tar_wsl,
                                  tmp_dir_wsl)
        self._check_cancel()

        # Phase 1 — Patch: find changed PCK files and patch the binary.
        # Owns 15–80% (MD5 diff 15–30, native pack 30–80).
        self._set_phase(1)
        self._set_band(15, 30)

        pck_dir = os.path.join(self.assets_dir, "pck")
        has_pck = os.path.isdir(pck_dir)

        # Find the Godot binary in the temp extract
        binary_wsl = ""
        try:
            binary_wsl = self.executor.run(
                f"find {tmp_dir_wsl!r} -name '*.x86_64' -type f | head -1",
                timeout=15,
            ).strip()
        except Exception:
            pass
        if not binary_wsl:
            raise PipelineError("Patch",
                "No Godot binary (.x86_64) found in the extracted archive.")

        self._log(f"Binary: {os.path.basename(binary_wsl)}", "info")

        # Detect changed PCK files by MD5 against the .checksums.md5
        # baseline emitted at Extract time.  Mtime-based detection
        # was unreliable: even with no user edits, re-extract and
        # cross-tool file-touching events shifted mtimes past the
        # baseline and the pipeline patched every file in the binary.
        changed_pck = []
        if has_pck:
            # .checksums.md5 lives at the OUTPUT (assets_dir) root,
            # not inside pck/ — it covers the whole extract.  Each
            # line is `<rel_path_from_assets_dir>\t<md5>`.
            checksums_file = os.path.join(self.assets_dir, ".checksums.md5")
            baseline_md5 = _read_baseline(self.assets_dir)

            # First: re-encode anything the user edited under
            # pck/_EDITABLE ASSETS/ back into the corresponding imported
            # binary in pck/.godot/imported/.  This is the May-format
            # workflow — pre-May extracts won't have an editable folder
            # so the call no-ops.  We pass the checksums file's mtime
            # as the baseline so inverse-conversion fires only for
            # files the user really touched after Extract.
            try:
                from .inverse_converter import apply_source_edits
                baseline_mtime_for_edits = (
                    os.path.getmtime(checksums_file)
                    if os.path.isfile(checksums_file) else 0)
                apply_source_edits(
                    pck_dir,
                    baseline_checksums_path=checksums_file,
                    baseline_mtime=baseline_mtime_for_edits,
                    log_cb=self._log,
                    progress_cb=self._bp,
                    cancel_cb=lambda: self._cancelled,
                    inject_loop_names=self.loop_names)
            except ImportError:
                pass

            _skip_names = {"gdre_export.log", ".checksums.md5", ".DS_Store",
                           "Thumbs.db", "desktop.ini", "_README.txt"}
            from .source_converter import (
                EDITABLE_DIR_NAME, LEGACY_DIR_NAMES)
            _editable_names = (EDITABLE_DIR_NAME,) + LEGACY_DIR_NAMES

            self._log("Comparing pck/ MD5s against extract baseline...",
                      "info")
            n_checked = 0
            # Pre-walk to get a file count for progress + cancel checks
            all_files = []
            for root, _dirs, files in os.walk(pck_dir):
                if ".autoconverted" in root:
                    continue
                rel_root = os.path.relpath(root, pck_dir)
                if any(rel_root == n or rel_root.startswith(n + os.sep)
                       for n in _editable_names):
                    continue
                for fname in files:
                    if fname in _skip_names:
                        continue
                    all_files.append(os.path.join(root, fname))

            # Cancel is heard between files: MD5-hashing a 1.5 GB binary
            # takes several seconds and the user shouldn't have to wait for
            # the rest on a cancelled run.
            modified = set(modified_files(
                self.assets_dir,
                {rel: baseline_md5[rel] for rel in
                 ("pck/" + os.path.relpath(p, pck_dir).replace("\\", "/")
                  for p in all_files) if baseline_md5.get(rel)},
                progress=lambda done, n, _changed: self._bp(
                    done, n, f"MD5-checking {done}/{n}...")
                if done % 25 == 0 else None,
                cancel=lambda: self._cancelled))
            self._check_cancel()

            for abs_path in all_files:
                rel_from_pck = os.path.relpath(
                    abs_path, pck_dir).replace("\\", "/")
                rel_from_assets = "pck/" + rel_from_pck
                if not baseline_md5.get(rel_from_assets):
                    changed_pck.append(rel_from_pck)
                    continue
                n_checked += 1
                if rel_from_assets in modified:
                    changed_pck.append(rel_from_pck)
            self._log(
                f"  MD5-compared {n_checked} file(s); "
                f"{len(changed_pck)} changed since Extract.",
                "info")

        # PAD-2125: scripts and scenes changed in the Godot editor project
        project_todo = self._godot_project_todo()
        if project_todo:
            n = sum(len(v[2]) for v in project_todo.values())
            self._log(f"Godot project: {n} changed file(s) since Extract.",
                      "info")

        n_edits = len(changed_pck)
        modes = self._modes_for_pack(binary_wsl)
        want_defaults = self._wants_defaults()
        if want_defaults and not changed_pck and not (
                self._detect_may_format(binary_wsl)
                or self._detect_pck_directory(binary_wsl)):
            self._log("  ! This game's pack has no file directory, so the "
                      "default settings can't be written into it.", "warning")
            want_defaults = False
            self.default_settings = None    # not in this build (app._on_done)
        if changed_pck or want_defaults or project_todo \
                or modes is not None:
            if changed_pck:
                self._log(f"Found {len(changed_pck)} modified source file(s):", "info")
                for f in changed_pck[:20]:
                    self._log(f"  {f}", "info")
                if len(changed_pck) > 20:
                    self._log(f"  ... and {len(changed_pck) - 20} more", "info")

                # Reimport: for files with .import sidecars, regenerate the
                # imported version (.sample, .oggvorbisstr, .ctex) so Godot
                # picks up the change at runtime.
                pck_dir_wsl = self.executor.to_exec_path(pck_dir)
                self._log("Reimporting assets for Godot...", "info")
                self._set_band(30, 33)
                self._bp(0, 100, "Reimporting assets...")
                extra = self._reimport_assets(changed_pck, pck_dir, pck_dir_wsl)
                if extra:
                    self._log(f"Reimported {len(extra)} imported asset(s)", "success")
                    changed_pck.extend(extra)

            self._log(f"Patching {len(changed_pck)} file(s) into binary...", "info")
            self._bp(100, 100, "Patching PCK...")

            # Detect BOF May 2026+ custom PCK format BEFORE patching the
            # GBOF magic.  May-format binaries can't be patched by GDRE
            # Tools — we use our own may_packer below.  We need the
            # local Windows-side binary path for that (not the WSL
            # executor path); the local copy lives in tmp_dir on the
            # executor's filesystem, which on Windows is reachable via
            # /mnt/c or \\wsl$\Ubuntu\... — both equivalent.
            use_may_packer = self._detect_may_format(binary_wsl)
            native_why = ("BOF May 2026+ custom PCK format (GDRE Tools "
                          "can't write this format)")
            if not use_may_packer and self._detect_pck_directory(binary_wsl):
                # A stock Godot 4 pack with its own file directory
                # (Labyrinth): the native packer rewrites that directory,
                # so no GDRE Tools here either.
                use_may_packer = True
                native_why = ("Godot pack with its own file directory "
                              "(GDRE Tools not needed)")

            # GDRE only recognises stock "GDPC" magic.  If this is a newer
            # BOF binary with "GBOF" magic, temporarily swap it so GDRE can
            # read the embedded PCK; we restore "GBOF" on the output binary
            # further down so the game still loads on the real machine.
            # Skip the swap for May format — our packer handles GBOF natively.
            if not use_may_packer:
                magic_status = _patch_pck_magic(
                    self.executor, binary_wsl,
                    _BOF_PCK_MAGIC, _GODOT_PCK_MAGIC, self._log,
                )
                was_bof_magic = magic_status.startswith("patched")
            else:
                was_bof_magic = True   # will be preserved by may_packer

            if project_todo and not use_may_packer:
                raise PipelineError("Patch",
                    "The Godot project's changes can't go into this game: "
                    "PAD can only rebuild Godot 4 packs that list their "
                    "files.")
            if use_may_packer:
                self._log(f"Detected {native_why} — using native packer.",
                          "info")
                self._set_band(33, 78)   # native pack owns 33–78%
                self._may_pack_binary(binary_wsl, pck_dir, changed_pck,
                                      project_todo, modes)
                # may_packer preserves the GBOF magic natively, so no
                # post-patch magic restore is needed.
            else:
                if want_defaults:
                    self._log("  ! This game's pack has no file directory, "
                              "so the default settings can't be written "
                              "into it.", "warning")
                self._set_band(33, 78)   # GDRE patch owns 33–78%
                pck_dir_wsl = self.executor.to_exec_path(pck_dir)
                tmp_binary_wsl = f"/var/tmp/bof_{_RUN}_{game_key}_patched.x86_64"
                gdre_prefix = self._gdre_prefix()

                # Write patch args to a temp script to avoid quoting / arg-length limits
                import base64 as _b64
                patch_script = f"/var/tmp/bof_{_RUN}_{game_key}_patch.sh"
                script_lines = [
                    "#!/bin/bash",
                    "set -e",
                    f'{gdre_prefix} \\',
                    f"  --pck-patch={binary_wsl!r} \\",
                    f"  --output={tmp_binary_wsl!r} \\",
                    f"  --embed={binary_wsl!r} \\",
                ]
                for i, rel in enumerate(changed_pck):
                    local_path = f"{pck_dir_wsl}/{rel}"
                    cont = " \\" if i < len(changed_pck) - 1 else ""
                    script_lines.append(
                        f"  --patch-file='{local_path}=res://{rel}'{cont}"
                    )
                script_b64 = _b64.b64encode(
                    ("\n".join(script_lines) + "\n").encode()
                ).decode()

                self.executor.run(
                    f"echo {script_b64!r} | base64 -d > {patch_script} && "
                    f"chmod +x {patch_script}",
                    timeout=30,
                )

                try:
                    for chunk in self.executor.stream(
                        f"bash {patch_script} 2>&1", timeout=GDRE_TIMEOUT
                    ):
                        for part in chunk.split("\r"):
                            part = part.strip()
                            if not part:
                                continue
                            pct_match = re.search(r'(\d+)%', part)
                            if pct_match:
                                pct = int(pct_match.group(1))
                                self._bp(pct, 100, f"Patching... {pct}%")
                            elif part:
                                self._log(f"  {part}", "info")
                except CommandError as e:
                    raise PipelineError("Patch",
                        f"GDRE patch failed:\n{e.output}\n\n"
                        f"Make sure GDRE Tools is installed and the changed files "
                        f"are valid Godot assets.")

                # Replace binary in the temp extract with the patched one
                try:
                    self.executor.run(
                        f"mv -f {tmp_binary_wsl!r} {binary_wsl!r} && "
                        f"chmod +x {binary_wsl!r}",
                        timeout=600,
                    )
                except CommandError as e:
                    raise PipelineError("Patch",
                        f"Failed to replace binary:\n{e.output}")

                # GDRE's output uses stock "GDPC" magic.  If the source binary
                # originally used BOF's "GBOF" marker, restore it on the new
                # binary before md5/tar — otherwise the game can't find its own
                # PCK at runtime.
                if was_bof_magic:
                    _patch_pck_magic(self.executor, binary_wsl,
                                     _GODOT_PCK_MAGIC, _BOF_PCK_MAGIC, self._log)

            if lay is not None:
                self._hand_over(tmp_dir_wsl, binary_wsl,
                                n_edits + sum(len(v[2]) for v in project_todo.values()))
                return

            # Update the md5 checksum file to match the patched binary
            binary_basename = os.path.basename(binary_wsl)
            self._bp(100, 100, "Checking the game program...")
            try:
                # a Mac without GNU's md5sum has its own md5
                self.executor.run(
                    f"cd {tmp_dir_wsl!r} && "
                    f"if command -v md5sum >/dev/null; "
                    f"then md5sum {binary_basename!r}; "
                    f"else md5 -r {binary_basename!r} | sed 's/ /  /'; fi"
                    f" > md5",
                    timeout=120,
                )
                self._log("Updated md5 checksum.", "info")
            except CommandError:
                self._log("Warning: could not update md5 file.", "error")

            self._log("Binary patched.", "success")
        else:
            self._log("No modified PCK files — using original binary.", "info")
            if lay is not None:
                self._done(True, "")
                return
        self._check_cancel()

        if self._remote is not None:
            try:
                bof_remote.add(self.executor, tmp_dir_wsl, self._remote, self._log)
            except (bof_remote.RemoteAccessError, CommandError) as e:
                raise PipelineError("Patch", f"Remote access could not be added:\n{e}")
            self._check_cancel()

        # Advance the update-version date so the game accepts this build as
        # newer code (otherwise it logs "no new code" and skips the .fun).
        self._log("Bumping update version date...", "info")
        self._bump_update_version(tmp_dir_wsl)
        self._check_cancel()

        # Phase 2 — Repack: the temp dir packed (same structure as the
        # original: the * glob in the script gives no ./ prefix), encrypted
        # and written to the output .fun in one pass.
        self._set_phase(2)
        self._set_band(78, 99)
        self._log(f"Packing and encrypting to "
                  f"{os.path.basename(self.output_fun_path)}...", "info")
        self._bp(0, 100, "Packing the update...")
        os.makedirs(os.path.dirname(self.output_fun_path) or ".", exist_ok=True)
        self._pack_update(tmp_dir_wsl, job_wsl, gpg_bin, passphrase,
                          out_fun_wsl)
        self._log("Update packed and encrypted.", "success")
        try:
            bof_remote.write_send_record(
                self.executor, self.output_fun_path, game_key, tmp_dir_wsl,
                binary_wsl, self._remote, self.original_fun, self._log)
        except (OSError, CommandError, ValueError) as e:
            self._log(f"The Send record could not be written ({e}): install "
                      f"this update from a USB stick.", "warning")
        self._check_cancel()

        # Phase 3 — Cleanup
        self._set_phase(3)
        self._set_band(99, 100)
        self._bp(0, 100, "Cleaning up...")
        try:
            self.executor.run(
                f"rm -rf {tmp_tar_wsl!r} {tmp_dir_wsl!r} {job_wsl!r} "
                f"/var/tmp/bof_{_RUN}_{game_key}_patch.sh /var/tmp/bof_convert.gd "
                f"/var/tmp/bof_{_RUN}_tex.webp 2>/dev/null; true",
                timeout=30,
            )
        except Exception:
            pass
        self._bp(100, 100, "Done.")
        self._log("Cleanup complete.", "success")

        modes_said = self._modes_folder()
        self._done(True,
            f"{game_info['display']} re-packed successfully.\n\n"
            f"Output: {self.output_fun_path}\n\n"
            f"Copy this .fun file to a USB drive (FAT32) and insert it "
            f"into the machine to install the update." + modes_said)
