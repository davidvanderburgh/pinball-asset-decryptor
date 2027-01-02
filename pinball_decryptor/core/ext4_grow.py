"""Grow files inside an ext4 partition by copying larger replacements over
them, letting the Linux kernel's ext4 driver do the block allocation.

Spike 2 patching is otherwise size-neutral: a replacement asset has to fit the
original file's byte slot, because we edit the card image at raw disk offsets
without a filesystem driver.  That crushes an oversized video into its (often
tiny) slot — which both looks bad and trips the game's content validation.

The stock manufacturer tools instead **grow** the asset file: same on-card
path, more bytes.  Reproducing that by hand would mean
writing an ext4 allocator (extent-tree edits, block/inode bitmaps, group + super
accounting) — the exact code that, if wrong, yields a card that won't mount.

So we don't.  On Windows/Linux we loop-mount the partition through the
platform's Linux (WSL2 on Windows, native elsewhere) and ``cp`` the full-size
file over the asset; the kernel grows the inode correctly and the filesystem
stays valid (verified with ``e2fsck``).  macOS has no ext4 driver and a sealed
read-only root, so there we go through e2fsprogs' ``debugfs`` instead (the
same battle-tested path the JJP plugin uses): ``kill_file`` + ``rm`` +
``write`` per asset against the partition opened at its raw offset
(``image.raw?offset=N``), then one ``e2fsck -fy`` to reconcile the free-count
accounting debugfs leaves stale.  This module is the thin, well-guarded
wrapper around both.
"""

import base64
import os
import re
import shlex
import subprocess
import sys

from . import pad_temp
from .executor import bundled_e2fsprogs_dir, create_executor


def _mb(n):
    return "%.0f MB" % (float(n) / 10 ** 6)


def no_space_message(need=None, avail=None, items=(), what="file(s)"):
    """The "it doesn't fit" message, with the numbers a user can act on.

    The scripts have always computed the shortfall and then thrown it away, so
    a modder whose 542 replaced videos and grown sound bank overran the card
    was told only that there was "not enough free space" — after twenty-odd
    minutes of encoding, with nothing to say how far over he was or what was
    taking the room (PAD-176).  The card's games partition is the size Stern
    made it for the original's card, so the answer is "take something out" -
    or build for a bigger SD card, which the Stern engine says after this
    sentence when it could help (engine._bigger_card_hint, card_size.py).

    *items* are ``(growth_in_bytes, card_path)`` pairs.  The biggest few are
    named because a mod's space is rarely spread evenly across its files.
    """
    msg = ("Not enough free space on the card's games partition to write the "
           "larger %s. They keep their stock content on the card." % what)
    if need is None or avail is None:
        return msg
    msg += (" This build is %s over: it grows files by %s and the partition "
            "has %s free, so something has to come out (fewer or smaller "
            "replacements, or fewer longer sounds)."
            % (_mb(max(need - avail, 0)), _mb(need), _mb(avail)))
    big = sorted(items, reverse=True)[:5]
    if big:
        msg += ("  Biggest: %s."
                % ", ".join("%s (+%s)" % (rel, _mb(d)) for d, rel in big))
    return msg


def parse_space_report(text):
    """``(need, avail, [(growth, card_path), ...])`` from a script's output.

    ``(None, None, [])`` when the markers aren't there, which is what an
    older script or a failure before the accounting ran looks like."""
    need = avail = None
    m = re.search(r"PAD_GROW_ENOSPC need=(\d+) avail=(\d+)", text or "")
    if m:
        need, avail = int(m.group(1)), int(m.group(2))
    items = [(int(d), rel) for d, rel in
             re.findall(r"PAD_GROW_ITEM (\d+) (\S+)", text or "")]
    return need, avail, items


class Ext4GrowError(Exception):
    """A file-growth operation failed (with a user-facing message).

    ``grown`` carries how many files had already grown successfully before
    the failure, so callers can report honest counts."""

    def __init__(self, message, grown=0):
        super().__init__(message)
        self.grown = grown


class Ext4GrowUnavailable(Ext4GrowError):
    """The platform can't mount ext4 (no WSL / no Linux) — caller should fall
    back to size-neutral behaviour and warn."""


class Ext4GrowNoSpace(Ext4GrowError):
    """The partition hasn't room for the requested growth.  Split out from the
    generic error so a caller can word it for what IT was growing — the base
    message says "file(s)" because the same path now carries videos, a
    re-serialised scene, a rebuilt game program and a grown sound bank, and it
    is wrong for e.g. a Partition Explorer swap on the OS partition.

    ``need`` and ``avail`` are the growth and the free space in bytes, and
    ``items`` the ``(growth, card_path)`` pairs, as the check measured them
    (``None`` / empty when it didn't get that far), so a caller can work out
    what would fit - the Stern engine names the one SD card size that does
    (engine._bigger_card_hint)."""

    def __init__(self, message, grown=0, need=None, avail=None, items=()):
        super().__init__(message, grown=grown)
        self.need = need
        self.avail = avail
        self.items = list(items or ())


def _no_space(text, grown=0):
    """The :class:`Ext4GrowNoSpace` for a script's failure output *text*."""
    need, avail, items = parse_space_report(text)
    return Ext4GrowNoSpace(no_space_message(need, avail, items), grown=grown,
                           need=need, avail=avail, items=items)


# Can the executor's Linux hand out a loop device?  ``losetup -f`` only ASKS
# for a free device (nothing is attached), so the probe is side-effect free —
# but it is the exact call ``_bash_script`` opens with, so it fails when and
# only when the mount would.  It matters because "WSL answers as root" is NOT
# the same thing: a WSL 1 distro passes ``echo ok`` while owning zero loop
# devices, which is how a 489-video write shipped nothing after the card's
# .sidx had already been rewritten (PAD-13).  The modprobe is a cheap
# remediation for a native kernel whose loop module simply isn't loaded, and
# harmless where the driver is built in (WSL2) or absent entirely (WSL1).
# The Stern prerequisite strip runs this same string (manufacturer.py) so the
# GUI indicator can never disagree with what the write path actually needs.
LOOP_PROBE = ("modprobe loop >/dev/null 2>&1 || true; "
              "losetup -f >/dev/null && echo ok")


def loop_unavailable_reason(ex, what="card image"):
    """``None`` when *ex*'s Linux can hand out a loop device, else a
    user-facing reason naming what to look at.  On Windows the classic culprit
    is a WSL 1 distro (no loop devices, ever), but a distro that has stopped
    starting fails the same probe — the message walks the user through telling
    them apart instead of leaving a bare losetup error to search for, and
    instead of naming one of them as the answer (PAD-113).

    Public because the JJP ISO flows need the same verdict: they loop-mount
    the ext4 image they extract from the .iso, so a distro without loop
    devices fails them exactly as it fails a Stern grow (PAD-45).  *what*
    names the thing that couldn't be mounted, since "card image" is Stern's
    noun and a JJP user is looking at an .iso."""
    try:
        ex.run(LOOP_PROBE, timeout=60)
        return None
    except Exception as e:  # noqa: BLE001 — executor raises CommandError
        lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
        detail = next((ln for ln in lines if "losetup" in ln),
                      lines[-1] if lines else "losetup -f failed")
        if sys.platform == "win32":
            # NEVER LEAD WITH A GUESS.  "This usually means WSL 1" read as a
            # diagnosis: the reporter checked (VERSION 2), ran the conversion
            # anyway, was told the distro was already version 2, and went on
            # to upgrade the whole distro in place hunting the fault it named
            # (PAD-113).  Three different machines fail this way and one
            # command separates them, so ask for that instead of picking one.
            # The prerequisite strip diagnoses the same states from the app,
            # where it can run the checks itself (prereqs._probe_wsl); this
            # runs mid-pipeline and stays pure.
            return ("WSL can't create a loop device to mount the %s (%s). "
                    "Look at the distro before changing anything: 'wsl -l -v' "
                    "in PowerShell. VERSION 1 has no loop devices and has to "
                    "be converted with 'wsl --set-version <name> 2'. VERSION "
                    "2 is not a version problem: run 'wsl --shutdown' and try "
                    "again. If even 'wsl -d <name> -- echo ok' fails, the "
                    "distro itself has stopped starting and no package or "
                    "conversion will help" % (what, detail))
        return ("this system can't create a loop device to mount the %s "
                "(%s); a loop device needs root, so run the app as root or "
                "with passwordless sudo, load the loop module (modprobe loop) "
                "or reboot, then try again" % (what, detail))


#: Where e2fsprogs keeps its binaries off a user's PATH: macOS (Homebrew keg-only,
#: MacPorts) and native Linux (Debian's /sbin and /usr/sbin are root's PATH only).
E2FSPROGS_DIRS = ("/opt/homebrew/opt/e2fsprogs/sbin",     # Homebrew ARM
                  "/usr/local/opt/e2fsprogs/sbin",        # Homebrew Intel
                  "/opt/local/sbin",                      # MacPorts
                  "/sbin", "/usr/sbin")                   # Linux (PAD-314)


def e2fsprogs_dirs():
    """:data:`E2FSPROGS_DIRS` behind the e2fsprogs the macOS app ships itself
    (PAD-573), which comes first: it is the copy every release is built and
    tested with, and on most Macs the only one there is."""
    own = bundled_e2fsprogs_dir()
    return ((own,) if own else ()) + E2FSPROGS_DIRS


def with_bundled_debugfs(probe):
    """A prerequisite *probe* for debugfs that also passes on the app's own
    copy (PAD-573)."""
    own = bundled_e2fsprogs_dir()
    if not own:
        return probe
    return "test -x %s || %s" % (shlex.quote(os.path.join(own, "debugfs")),
                                 probe)


def _find_e2fsprogs():
    """Locate the e2fsprogs binaries: macOS keeps them keg-only (Homebrew) and a
    Linux user's PATH leaves out /sbin, where Debian puts them.

    Returns ``{"debugfs": path, "e2fsck": path}`` or ``None`` if either is
    missing.  dumpe2fs is deliberately NOT used: 1.47.x resolves its device
    argument through blkid WITHOUT first splitting the ``?offset=`` suffix
    (unlike e2fsck, which does), so ``dumpe2fs image.raw?offset=N`` dies with
    "Unable to resolve '-h'" — free space is read via ``debugfs stats -h``
    instead, which never goes through blkid.
    """
    import shutil
    dirs = e2fsprogs_dirs()
    tools = {}
    for name in ("debugfs", "e2fsck"):
        for d in dirs:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                tools[name] = p
                break
        else:
            p = shutil.which(name)
            if not p:
                return None
            tools[name] = p
    return tools


#: How to install e2fsprogs, per platform (the debugfs route's one need)
E2FSPROGS_HINT = {"darwin": "brew install e2fsprogs",
                  "linux": "sudo apt install e2fsprogs (Debian/Ubuntu), or your distro's "
                           "e2fsprogs package"}


def uses_debugfs(platform=None):
    """Does this platform write into the card image with e2fsprogs' debugfs instead
    of a loop mount? macOS always has; native Linux since PAD-314 (Ales): the loop
    mount needs root, which a GUI app has no terminal to ask sudo for, so every build
    on a Linux desktop left its new files off the card. debugfs writes a user's own
    image file as the user."""
    p = platform or sys.platform
    return p == "darwin" or p.startswith("linux")


def _start_check(ex):
    """``ex.check_available()``, its text ready to go into a sentence that ends itself."""
    ok, msg = ex.check_available()
    return ok, msg if ok else str(msg).rstrip(". ")


def available():
    """``(ok, message)`` — whether ext4 growth can run on this platform."""
    if uses_debugfs():
        if _find_e2fsprogs() is None:
            return False, ("e2fsprogs isn't installed — install it with: %s"
                           % E2FSPROGS_HINT["darwin" if sys.platform == "darwin" else "linux"])
        return True, "macOS debugfs" if sys.platform == "darwin" else "Linux debugfs"
    try:
        ex = create_executor()
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    ok, msg = _start_check(ex)
    if not ok:
        return False, msg
    reason = loop_unavailable_reason(ex)
    if reason:
        return False, reason
    return True, msg


#: The one directory a delivery may CREATE: a scene's ``scene.assets``, when the scene's own
#: directory is there (item 164: a clip grafted into The Munsters' HUD scene, which has no
#: asset files of its own). Any other missing directory still stops the delivery by name.
MAKE_DIR = "scene.assets"


#: Simon (2026-12-04): the folder at the games partition's root that carries the project a card was built from
#: (core/project_bundle.CARD_DIR): a delivery may create it too
BUNDLE_DIR = ".pad_project"


def _makes_dir(card_rel):
    """The ``(dir, its parent)`` a job may create, or ``None``."""
    parts = card_rel.strip("/").split("/")
    if len(parts) >= 3 and parts[-2] == MAKE_DIR:
        return "/".join(parts[:-1]), "/".join(parts[:-2])
    if len(parts) == 2 and parts[0] == BUNDLE_DIR:
        return BUNDLE_DIR, ""
    return None


def _losetup(args):
    """The script line that sets ``$LOOP`` to a loop device over *args*
    (``losetup``'s offset/size/file words), in direct-I/O mode (PAD-1736).

    The card image is a file on a Windows drive, which WSL reaches through its
    file share: a plain loop device writes it back a page at a time, and the
    copies of a Godzilla build with 22 modes (image.bin, 45 sound banks, the
    modes' files) took 3 minutes of a 7-minute rebuild.  Direct I/O hands
    the share the copies' own large writes: 1.5 GB into a loop-mounted ext4
    image on C: took 60 s plain and 19 s direct, measured twice each.  A
    ``losetup`` without the option (busybox, util-linux before 2.29) gets the
    plain loop it always had; a file system that cannot take direct I/O gets
    one from the kernel, which falls back by itself."""
    return ('LOOP=$(losetup --find --show --direct-io=on %s 2>/dev/null '
            '|| losetup --find --show %s)' % (args, args))


def _bash_script(loop_off, jobs_exec, image_exec, luks=None,
                 part_size=None):
    """Compose the mount → free-space check → cp → sync → unmount script.

    *jobs_exec* is ``[(card_rel, src_exec_path), ...]`` with exec-side paths.
    Everything is shell-quoted; the script cleans up its loop device and mount
    on any exit via a trap so a mid-run failure never leaves the card mounted.

    *luks* (PAD-1186): the partition is a LUKS2 volume (a Stern Spike 3
    card's games partition) - ``{"key", "offset", "sector_size", "cipher"}``,
    its volume key and data segment - see :func:`_bash_script_luks`.
    """
    if luks is not None:
        return _bash_script_luks(loop_off, jobs_exec, image_exec, luks,
                                 part_size)
    lines = [
        "set -e",
        "IMG=%s" % shlex.quote(image_exec),
        "OFF=%d" % loop_off,
        "LOOP=",
        # A fresh temp dir as the mountpoint — /mnt is not universally
        # writable (and does not even exist on some hosts).
        "MP=$(mktemp -d /var/tmp/pad_grow_XXXXXX)",
        # Clean up loop + mount no matter how we exit.
        # syncfs on THIS filesystem, never a bare `sync`: under WSL2 a global sync also
        # flushes the virtiofs mounts of the Windows drives and can park in D state for
        # good (2026-09-16: a card build hung 15 minutes after its copies had landed).
        'cleanup() { sync -f "$MP" 2>/dev/null; umount "$MP" 2>/dev/null || true; '
        '[ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null || true; '
        'rmdir "$MP" 2>/dev/null || true; }',
        "trap cleanup EXIT",
        _losetup('-o "$OFF" "$IMG"'),
        'mount "$LOOP" "$MP"',
    ]
    return "\n".join(lines + _job_lines(jobs_exec))


#: the heredoc delimiter the dm-crypt helper's source travels under
_DMPY_EOF = "PAD_DMCRYPT_PY_EOF"


def _bash_script_luks(loop_off, jobs_exec, image_exec, luks, part_size,
                      body=None, mount=True):
    """:func:`_bash_script` through dm-crypt (PAD-1186): loop -> a dm-crypt
    mapping of the data segment with the volume key -> mount it -> the same
    copies.  The mapping is made by :mod:`.dmcrypt` (its source travels in
    the script and runs with the Linux's python3: device-mapper ioctls, no
    cryptsetup, which the app's own PAD Runtime image does not carry).  The
    key sits only in a 0600 file in /dev/shm until the mapping is made.  Exit
    5 with ``PAD_GROW_NOCRYPT`` when this Linux has no python3 or no
    device-mapper (:func:`grow_files` makes that
    :class:`Ext4GrowUnavailable`)."""
    # read, not imported: it runs in the Linux, and needs fcntl
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "dmcrypt.py"), encoding="utf-8") as f:
        helper = f.read()
    if _DMPY_EOF in helper:                          # never: the heredoc's end
        raise ValueError("dmcrypt.py names the script's heredoc delimiter")
    if luks.get("cipher", "aes-xts-plain64") != "aes-xts-plain64":
        raise Ext4GrowUnavailable(
            "Can't grow files on this encrypted card: its volume uses %s, "
            "which the app does not map. The affected file(s) keep their "
            "stock content on the card." % luks.get("cipher"))
    key = bytes(luks["key"])
    esc = "".join("\\x%02x" % b for b in key)
    seg = int(luks.get("offset", 0))
    secsz = int(luks.get("sector_size", 512) or 512)
    if not part_size:
        raise ValueError("an encrypted partition needs its size")
    length = (int(part_size) - seg) // 512
    lines = [
        "set -e",
        "IMG=%s" % shlex.quote(image_exec),
        "OFF=%d" % loop_off,
        "LOOP=", "DM=", "KF=", "DMPY=",
        "MP=$(mktemp -d /var/tmp/pad_grow_XXXXXX)",
        'cleanup() { [ -n "$KF" ] && rm -f "$KF"; sync -f "$MP" 2>/dev/null; '
        'umount "$MP" 2>/dev/null || true; '
        '[ -n "$DM" ] && python3 "$DMPY" close "$DM" 2>/dev/null || true; '
        '[ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null || true; '
        '[ -n "$DMPY" ] && rm -f "$DMPY"; '
        'rmdir "$MP" 2>/dev/null || true; }',
        "trap cleanup EXIT",
        'command -v python3 >/dev/null 2>&1 || '
        '{ echo "PAD_GROW_NOCRYPT no python3" >&2; exit 5; }',
        'modprobe dm_crypt 2>/dev/null || true',
        '[ -e /dev/mapper/control ] || '
        '{ echo "PAD_GROW_NOCRYPT no dm-crypt" >&2; exit 5; }',
        'DMPY=$(mktemp /dev/shm/pad_dm_XXXXXX)',
        "cat > \"$DMPY\" <<'%s'\n%s\n%s" % (_DMPY_EOF, helper.rstrip("\n"),
                                             _DMPY_EOF),
        _losetup('-o "$OFF" --sizelimit %d "$IMG"' % int(part_size)),
        'KF=$(mktemp /dev/shm/pad_vk_XXXXXX)',
        'chmod 600 "$KF"',
        "printf '%%b' '%s' > \"$KF\"" % esc,
        'DM=pad_s3_$$',
        'NODE=$(python3 "$DMPY" open "$DM" "$LOOP" %d %d "$KF" %d) || '
        '{ echo "PAD_GROW_NOCRYPT no dm-crypt" >&2; DM=; exit 5; }'
        % (seg // 512, length, secsz),
        'rm -f "$KF"; KF=',
    ]
    # PAD-2509: a resize works on the unmounted "$NODE"
    if mount:
        lines.append('mount "$NODE" "$MP"')
    # PAD-1272: *body* (lines over the mounted "$MP") in place of the copies
    return "\n".join(lines + (list(body) if body is not None
                               else _job_lines(jobs_exec, new_mode=LUKS_NEW_MODE & 0o7777)))


#: The copies are flushed to the card each time this many bytes have gone in, and a flush that
#: fails copies those files again, up to :data:`LAND_TRIES` times (PAD-2509).  A card on a Windows
#: drive is written through WSL's file share with direct I/O, and one write of a 23 GB delivery was
#: refused with ENOMEM on a busy computer: ``cp`` had long moved on, only the last ``sync`` said so,
#: and the whole build was lost.
LAND_BYTES = 1 << 30
LAND_TRIES = 3
#: What a copy may take: half an hour, or longer for a big delivery (a 256 GB card has room for
#: 195 GB of it) at this many bytes a second.
SLOWEST_COPY = 8_000_000


def _copy_timeout(floor, jobs):
    """Seconds the copies of *jobs* may take, *floor* at least."""
    total = 0
    for _rel, src in jobs:
        try:
            total += os.path.getsize(src)
        except OSError:
            pass
    return max(floor, total // SLOWEST_COPY)


def _land_lines():
    """The script's ``land``: flush ``$MP``, and copy again what went in since the last flush
    when that fails.  syncfs tells an error once, so the flush after the second copy is the
    second copy's own."""
    return [
        "SRC=(); DST=(); held=0",
        "land() {",
        "  local t i",
        "  for t in $(seq %d); do" % LAND_TRIES,
        '    if sync -f "$MP"; then SRC=(); DST=(); held=0; return 0; fi',
        "    [ $t -lt %d ] || return 1" % LAND_TRIES,
        '    echo "PAD_GROW_AGAIN ${#SRC[@]}"',
        "    sleep $((t * 2))",
        '    for i in "${!SRC[@]}"; do cp "${SRC[$i]}" "${DST[$i]}"; done',
        "  done",
        "}",
    ]


def _job_lines(jobs_exec, new_mode=None):
    """The free-space check, the copies and the done marker, over ``$MP``."""
    lines = [
        # Sum the net growth (new size - current size) and compare to free bytes
        # on the mounted filesystem, so we fail clearly instead of ENOSPC
        # mid-copy (which could leave a truncated asset).
        "need=0",
    ]
    for card_rel, src in jobs_exec:
        tgt = '"$MP"/' + shlex.quote(card_rel)
        s = shlex.quote(src)
        lines.append(
            'cur=$( [ -f %s ] && stat -c%%s %s || echo 0 ); '
            'new=$(stat -c%%s %s); d=$((new-cur)); '
            '[ "$d" -gt 0 ] && { need=$((need+d)); '
            'echo "PAD_GROW_ITEM $d %s"; } || true'
            % (tgt, tgt, s, shlex.quote(card_rel)))
    lines += [
        "avail=$(df -B1 --output=avail \"$MP\" | tail -1 | tr -d ' ')",
        'if [ "$need" -gt "$avail" ]; then '
        'echo "PAD_GROW_ENOSPC need=$need avail=$avail" >&2; exit 3; fi',
        'echo "PAD_GROW_SPACE need=$need avail=$avail"',
    ] + _land_lines()
    for i, (card_rel, src) in enumerate(jobs_exec):
        tgt = '"$MP"/' + shlex.quote(card_rel)
        made = _makes_dir(card_rel)
        if made:
            lines.append('if [ ! -e "$MP"/%s ] && [ -d "$MP"/%s ]; then mkdir "$MP"/%s; '
                         'chown --reference="$MP"/%s "$MP"/%s; chmod --reference="$MP"/%s "$MP"/%s; fi'
                         % (shlex.quote(made[0]), shlex.quote(made[1]), shlex.quote(made[0]),
                            shlex.quote(made[1]), shlex.quote(made[0]), shlex.quote(made[1]),
                            shlex.quote(made[0])))
        lines.append(
            'if [ ! -e "$(dirname %s)" ]; then '
            'echo "PAD_GROW_NODIR %s" >&2; exit 4; fi' % (tgt, shlex.quote(card_rel)))
        if new_mode is None:
            lines.append("cp %s %s" % (shlex.quote(src), tgt))
        else:       # PAD-2175: a new file the card's stock mode, not the Windows drive's 0777
            lines.append('n=; [ -e %s ] || n=1; cp %s %s; [ -z "$n" ] || chmod %o %s'
                         % (tgt, shlex.quote(src), tgt, new_mode, tgt))
        lines.append('echo "PAD_GROW_OK %d %s"' % (i, shlex.quote(card_rel)))
        lines.append('SRC+=(%s); DST+=(%s); held=$((held + $(stat -c%%s %s)))'
                     % (shlex.quote(src), tgt, shlex.quote(src)))
        lines.append('[ "$held" -lt %d ] || land' % LAND_BYTES)
    lines += ['land', 'echo "PAD_GROW_DONE"']
    return lines


def grow_files(image_path, part_offset, jobs, log=None, cancel=None,
               timeout=1800, luks=None, part_size=None):
    """Copy each ``(card_rel, host_src_path)`` in *jobs* over its file inside
    the ext4 partition at *part_offset* in *image_path*, growing the inode.

    *card_rel* is the ``/``-relative path inside the partition (no leading
    slash); *host_src_path* is a full-size source file on the host.  Returns
    the number of files grown.  Raises :class:`Ext4GrowUnavailable` when the
    platform can't mount ext4 (caller should fall back), or
    :class:`Ext4GrowError` on any mount/copy failure.

    *luks* / *part_size* (PAD-1186): the partition is a LUKS2 volume,
    mapped through dm-crypt with its volume key and data segment
    (:func:`_bash_script_luks`; WSL2 / Linux only).
    """
    log = log or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)
    # A job whose source file has gone missing used to be dropped here without
    # a word, and the caller read the resulting "0 grown" as an ordinary
    # failure.  That is how a deleted scratch file turned into cards that had
    # their .sidx already rewritten for a firmware which was never copied on
    # (see engine._compute_patches' grow_work note).  Never drop one quietly.
    missing = [rel for rel, src in jobs if not (src and os.path.isfile(src))]
    for rel in missing:
        log("Can't write %s onto the card: the prepared file is missing from "
            "the build's scratch space. This is a bug — please report it."
            % rel, "error")
    jobs = [(rel.lstrip("/"), src) for rel, src in jobs
            if src and os.path.isfile(src)]
    if not jobs:
        if missing:
            raise Ext4GrowError(
                "None of the %d prepared file(s) could be found on disk when "
                "it was time to copy them onto the card." % len(missing))
        return 0

    if luks is not None and luks_userspace():      # PAD-2175: a Mac, a Linux desktop
        return _grow_files_luks(image_path, part_offset, jobs, luks, part_size,
                                log, timeout)
    if uses_debugfs():                   # macOS, and native Linux (PAD-314)
        return _grow_files_debugfs(image_path, part_offset, jobs, log, cancel,
                                   timeout)

    ex = create_executor()
    ok, msg = _start_check(ex)
    if not ok:
        raise Ext4GrowUnavailable(
            "Can't grow files on this system: %s. The affected "
            "file(s) keep their stock content on the card." % msg)
    # Re-checked here (not only in available()) so a caller that skipped the
    # planning-time check still degrades to the graceful Unavailable path —
    # a loop-less host used to reach losetup inside the mount script and come
    # back as a raw Ext4GrowError with no hint at the fix (PAD-13).
    reason = loop_unavailable_reason(ex)
    if reason:
        raise Ext4GrowUnavailable(
            "Can't grow files on this system: %s. The affected "
            "file(s) keep their stock content on the card." % reason)

    image_exec = ex.to_exec_path(image_path)
    jobs_exec = [(rel, ex.to_exec_path(src)) for rel, src in jobs]

    log("Growing %d file(s) to full size via the Linux filesystem "
        "driver..." % len(jobs), "info")
    script = _bash_script(part_offset, jobs_exec, image_exec,
                          luks=luks, part_size=part_size)
    # Ship the script through a base64 temp FILE, not the command line:
    #  * base64 (pure ASCII) survives wsl.exe's argument mangling, which would
    #    otherwise corrupt the script's shell quoting (``-o "$OFF"`` -> ``""``);
    #  * a file avoids the Windows command-line length limit, which a run of
    #    dozens of copy commands blows past (WinError 206).
    import tempfile
    b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
    fd, tmp = tempfile.mkstemp(suffix=".b64", prefix="pad_grow_")
    try:
        os.write(fd, b64.encode("ascii"))
        os.close(fd)
        tmp_exec = ex.to_exec_path(tmp)
        out = ex.run("base64 -d < %s | bash" % shlex.quote(tmp_exec),
                     timeout=_copy_timeout(timeout, jobs))
    except Exception as e:  # noqa: BLE001 — executor raises CommandError
        text = str(e)
        # Files copied before a mid-run failure DID land (each prints its
        # PAD_GROW_OK marker first) — surface that count to the caller.
        n_ok = text.count("PAD_GROW_OK ")
        if "PAD_GROW_NOCRYPT" in text:
            raise Ext4GrowUnavailable(
                "Can't grow files on an encrypted card on this system: its "
                "Linux (WSL2) has no %s. The affected file(s) keep their "
                "stock content on the card."
                % ("python3" if "no python3" in text else
                   "dm-crypt")) from e
        if "PAD_GROW_ENOSPC" in text:
            raise _no_space(text, grown=n_ok) from e
        raise Ext4GrowError(
            "Couldn't grow files:\n%s" % text, grown=n_ok) from e
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass

    grown = out.count("PAD_GROW_OK ")
    for line in out.splitlines():
        if line.startswith("PAD_GROW_OK "):
            rel = line.split(" ", 2)[-1]
            log("  grew %s" % rel, "info")
    log("Grew %d file(s) to full size (filesystem left valid)." % grown,
        "success")
    return grown


def run_on_luks(image_path, part_offset, body, luks, part_size, timeout=900,
                mount=True):
    """PAD-1272: run *body* - shell lines over the mounted volume ``"$MP"`` -
    on the LUKS2 ext4 partition at *part_offset* of *image_path* (a Stern
    Spike 3 card's games partition), through dm-crypt exactly as
    :func:`grow_files` copies files there.  Without *mount* the volume is only
    mapped, and *body* works on the device ``"$NODE"``.  *body* is ``(to_exec) -> lines``:
    *to_exec* turns a host path into the Linux's.  Returns the script's
    output.  Raises :class:`Ext4GrowUnavailable` when this system cannot map
    the volume (macOS, native Linux, no dm-crypt or python3), or
    :class:`Ext4GrowError` with the output when the script fails."""
    if uses_debugfs():
        raise Ext4GrowUnavailable(
            "Can't change files on an encrypted card on this system through "
            "dm-crypt (run_on_luks_debugfs is this system's way).")
    ex = create_executor()
    ok, msg = _start_check(ex)
    if not ok:
        raise Ext4GrowUnavailable("Can't change files on this card on this "
                                  "system: %s." % msg)
    reason = loop_unavailable_reason(ex)
    if reason:
        raise Ext4GrowUnavailable("Can't change files on this card on this "
                                  "system: %s." % reason)
    script = _bash_script_luks(part_offset, (), ex.to_exec_path(image_path),
                               luks, part_size, body=body(ex.to_exec_path),
                               mount=mount)
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".b64", prefix="pad_luks_")
    try:
        os.write(fd, base64.b64encode(script.encode("utf-8")))
        os.close(fd)
        try:
            return ex.run("base64 -d < %s | bash"
                          % shlex.quote(ex.to_exec_path(tmp)), timeout=timeout)
        except Exception as e:  # noqa: BLE001 - executor raises CommandError
            text = str(e)
            if "PAD_GROW_NOCRYPT" in text:
                raise Ext4GrowUnavailable(
                    "Can't change files on an encrypted card on this system: "
                    "its Linux (WSL2) has no %s."
                    % ("python3" if "no python3" in text else "dm-crypt")) from e
            raise Ext4GrowError(text) from e
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# --------------------------------------------------------------------------
# macOS: no ext4 driver, no loop devices — go through e2fsprogs' debugfs.
# --------------------------------------------------------------------------

def _run_tool(argv, timeout, what):
    """Run an e2fsprogs binary directly (no shell — paths pass as argv), and
    return combined output.  *what* names the step for error messages."""
    try:
        result = subprocess.run(argv, capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise Ext4GrowError("%s timed out after %ds" % (what, timeout)) from e
    out = (result.stdout or "") + (result.stderr or "")
    return result.returncode, out


def _debugfs(tools, dev, command, timeout, writable=True):
    """One ``debugfs -R`` command against *dev*.  debugfs exits 0 even when
    the command itself failed, so failures are detected from the output."""
    argv = [tools["debugfs"]] + (["-w"] if writable else []) + \
        ["-R", command, dev]
    rc, out = _run_tool(argv, timeout, "debugfs %s" % command.split()[0])
    lowered = out.lower()
    if rc != 0 or "ext2_lookup" in lowered or "ext2fs_" in lowered \
            or "could not allocate" in lowered or "not found" in lowered:
        raise Ext4GrowError("debugfs '%s' failed:\n%s"
                            % (command, out.strip()))
    return out


def _debugfs_file_size(tools, dev, card_rel, timeout):
    """Size in bytes of */card_rel* inside *dev*, or ``None`` if absent."""
    import re
    argv = [tools["debugfs"], "-R", 'stat "/%s"' % card_rel, dev]
    rc, out = _run_tool(argv, timeout, "debugfs stat")
    m = re.search(r"Size:\s*(\d+)", out)
    return int(m.group(1)) if (rc == 0 and m) else None


def _wants_exec(src):
    """Should the inode debugfs creates for *src* be executable?  An ELF
    (the game program) always; anything else only when the host copy already
    carries an execute bit.  Content-based first so the verdict is the same
    on a Windows host, whose stat reports no execute bits at all."""
    try:
        with open(src, "rb") as f:
            if f.read(4) == b"\x7fELF":
                return True
        return bool(os.stat(src).st_mode & 0o111)
    except OSError:
        return False


def _grow_files_debugfs(image_path, part_offset, jobs, log, cancel, timeout):
    """macOS growth: replace each asset inside the ext4 partition via debugfs
    (``kill_file`` frees the old blocks, ``rm`` drops the entry, ``write``
    allocates the full-size copy), then one ``e2fsck -fy`` to reconcile the
    free block/inode counts debugfs leaves stale.  Verified bit-exact against
    a loop-mounted reference."""
    tools = _find_e2fsprogs()
    if tools is None:
        raise Ext4GrowUnavailable(
            "Can't grow files on this system: e2fsprogs isn't "
            "installed (%s). The affected videos keep "
            "their stock content on the card."
            % E2FSPROGS_HINT["darwin" if sys.platform == "darwin" else "linux"])
    if "?" in image_path:
        # unix_io splits the device name on '?' for its offset= suffix.
        raise Ext4GrowError(
            "The image path contains a '?' (%s), which the ext4 tools can't "
            "open. Rename the file and try again." % image_path)
    dev = "%s?offset=%d" % (image_path, part_offset)

    log("Growing %d file(s) to full size via debugfs..." % len(jobs),
        "info")

    # Free-space guard: fail clearly up front instead of ENOSPC mid-write
    # (which would leave a partially-written asset).  Read via debugfs, not
    # dumpe2fs — see _find_e2fsprogs for why dumpe2fs chokes on ?offset=.
    import re
    rc, head = _run_tool([tools["debugfs"], "-R", "stats -h", dev], 60,
                         "debugfs stats")
    mf = re.search(r"^Free blocks:\s*(\d+)", head, re.M)
    mb = re.search(r"^Block size:\s*(\d+)", head, re.M)
    if rc != 0 or not (mf and mb):
        raise Ext4GrowError(
            "Couldn't read the card's games partition (the card image was not "
            "modified by this step):\n%s" % head.strip())
    avail = int(mf.group(1)) * int(mb.group(1))
    need = 0
    items = []
    for card_rel, src in jobs:
        cur = _debugfs_file_size(tools, dev, card_rel, 60) or 0
        d = max(os.path.getsize(src) - cur, 0)
        need += d
        if d:
            items.append((d, card_rel))
    if need > avail:
        raise Ext4GrowNoSpace(no_space_message(need, avail, items),
                              need=need, avail=avail, items=items)

    grown, touched = 0, False
    try:
        for card_rel, src in jobs:
            if cancel():
                break
            tgt = '"/%s"' % card_rel
            touched = True
            # A file the card NEVER HAD is a legitimate job: a mode's own asset,
            # indexed by a freshly appended .sidx record (item 129).  kill_file and
            # rm both fail on a path that does not exist yet and _debugfs raises on
            # "not found", so creating one used to die on the very first command --
            # while the Linux path created it happily with a plain `cp`.  Free the
            # old blocks only when there ARE old blocks; `write` makes the inode
            # either way.
            exists = _debugfs_file_size(tools, dev, card_rel, 60) is not None
            if exists:
                _debugfs(tools, dev, "kill_file %s" % tgt, 120)
                _debugfs(tools, dev, "rm %s" % tgt, 120)
            else:
                # Match the Linux script's PAD_GROW_NODIR guard and name the
                # directory: debugfs would otherwise fail deep inside `write`
                # with nothing saying which parent was missing.
                parent = card_rel.rsplit("/", 1)[0] if "/" in card_rel else ""
                made = _makes_dir(card_rel)
                if made and _debugfs_file_size(tools, dev, made[0], 60) is None:
                    _debugfs(tools, dev, 'mkdir "/%s"' % made[0], 120)
                if parent:
                    prc, pout = _run_tool(
                        [tools["debugfs"], "-R", 'stat "/%s"' % parent, dev],
                        60, "debugfs stat")
                    if prc != 0 or "Inode:" not in pout:
                        raise Ext4GrowError(
                            "Can't create /%s on the card: its directory /%s "
                            "does not exist." % (card_rel, parent))
                log("  creating %s (new file)" % card_rel, "info")
            _debugfs(tools, dev, 'write "%s" %s' % (src, tgt), timeout)
            want = os.path.getsize(src)
            got = _debugfs_file_size(tools, dev, card_rel, 60)
            if got != want:
                raise Ext4GrowError(
                    "debugfs wrote %s B of %s B for %s — the file was left "
                    "incomplete on the card image." % (got, want, card_rel))
            if _wants_exec(src):
                # debugfs ``write`` creates the inode with the HOST file's
                # mode, and a staged game ELF opened "wb" is 0644 unless the
                # engine chmod'ed it: the card's game_monitor then execs it,
                # gets EACCES, and shows RESTARTING GAME forever.  Stock cards
                # carry the game at 0100775 and every asset at 0100664, so
                # only an executable (an ELF, or a source already marked
                # executable) is promoted -- a grown video keeps its mode.
                _debugfs(tools, dev,
                         "set_inode_field %s mode 0100755" % tgt, 120)
            grown += 1
            log("  grew %s" % card_rel, "info")
    except Ext4GrowError as e:
        e.grown = grown
        raise
    finally:
        # debugfs updates the bitmaps but not the free-count summaries;
        # e2fsck reconciles them (exit 1 = "errors corrected" — expected).
        # Runs even after a mid-loop failure so already-grown files never
        # ship with stale accounting.
        if touched:
            rc, out = _run_tool([tools["e2fsck"], "-fy", dev], timeout,
                                "e2fsck")
            if rc not in (0, 1, 2):
                raise Ext4GrowError(
                    "e2fsck could not repair the card's games partition after "
                    "growth (exit %d):\n%s" % (rc, out.strip()[-2000:]))
    log("Grew %d file(s) to full size (filesystem left valid)." % grown,
        "success")
    return grown


# --------------------------------------------------------------------------
# Item 149: a delivery that is BYTE-IDENTICAL from one build to the next.
# --------------------------------------------------------------------------
# A second Write of the same project must give the same card.  The kernel path
# above cannot: two runs of grow_files with the same jobs into two copies of
# one image differ in 217 bytes (measured 2026-09-16 in PAD-Runtime, 150 MB +
# 1.2 MB + a new 3 MB file + 301 KB into a 600 MB ext4): the journal's commit
# blocks (119), s_last_mounted (the random mktemp mountpoint), s_mtime/s_wtime,
# every touched inode's ctime/mtime (and a new inode's atime/crtime), the
# random i_generation of a new inode, i_version, and their checksums.  No data
# block moved.  The same jobs through debugfs with libext2fs's clock pinned
# (E2FSPROGS_FAKE_TIME) and e2fsck's (E2FSCK_TIME) differ in ZERO bytes and
# e2fsck is clean - so a build that must be reproducible delivers this way.
#
# Beyond the macOS sequence it keeps each replaced file's mode, owner and group
# (debugfs `write` takes them from the HOST file, which on a Windows drive is
# 0777), and gives a new file the stock asset mode 0100664 and its directory's
# owner.

#: The mode a new file gets: what every stock asset on a Spike 2 card carries.
PINNED_NEW_MODE = 0o100664
#: PAD-2175: and on an encrypted (Spike 3) card's games volume, where every stock file is
#: 0644 - by either way of writing it (dm-crypt or the app's own), so the two cards match.
LUKS_NEW_MODE = 0o100644

# Every debugfs run opens the card's filesystem afresh, and on Windows the card
# sits on a Windows drive the executor's Linux reads over 9p: about 0.2 s an
# open on a 16 GB card, and the delivery used to open it four or five times a
# file (a stat for the room, another for the old mode, the write, the size
# check), 400 opens for a Godzilla card's 81 files, two of its build's minutes
# (PAD-599).  Now one read-only session stats every path up front, one
# ``debugfs -w`` session runs every job's commands in order, and one more reads
# back every size; the commands, and so the bytes, are the ones the per-file
# runs gave.

_PINNED_HEAD = r'''set -e
export E2FSPROGS_FAKE_TIME=@EPOCH@ E2FSCK_TIME=@EPOCH@
DEV=@DEV@
# PAD_Z (PAD-1798): a Linux-local copy's run keeps an undo file of each writing
# session there, to say which blocks went back to the card; unset, nothing
Z1=; Z2=; Z3=; [ -z "${PAD_Z:-}" ] || { Z1="-z $PAD_Z/w.undo"; Z2="-z $PAD_Z/m.undo"; Z3="-z $PAD_Z/f.undo"; }
command -v debugfs >/dev/null && command -v e2fsck >/dev/null || { echo "PAD_GROW_NOTOOLS debugfs/e2fsck" >&2; exit 5; }
LOG=$(mktemp /var/tmp/pad_pinned_XXXXXX)
trap 'rm -f "$LOG" "$LOG.cmd" "$LOG.ecmd" "$LOG.q" "$LOG.st" "$LOG.fst" "$LOG.ix" "$LOG.x" "$LOG.exq" "$LOG.exo" "$LOG.err"' EXIT
# a reading session; one that ends badly says why: under set -e it used to stop the script
# without a word (PAD-2817)
dbgread() {
    local rc=0; debugfs -f "$1" "$DEV" > "$2" 2> "$LOG.err" || rc=$?
    [ "$rc" = 0 ] || { echo "PAD_GROW_DEBUGFS: reading the card, exit $rc: $(cat "$LOG.err")" >&2; exit 6; }
}
# one debugfs -f session's "stat" answers -> "<path>\t<size> <mode> <uid> <gid>"
# per path that is there (each command is echoed as "debugfs: stat "<path>"")
stparse() {
    awk '
        function out() { if (p != "" && m != "") printf "%s\t%s %s %s %s\n", p, s, m, u, g }
        /^debugfs: / { out(); p = ""; m = ""
                       if ($0 ~ /^debugfs: stat "/) { p = $0; sub(/^debugfs: stat "/, "", p); sub(/"$/, "", p) }
                       next }
        /^Inode:/ { for (i = 1; i < NF; i++) if ($i == "Mode:") m = $(i + 1) }
        /^User:/  { u = $2; g = $4; for (i = 1; i < NF; i++) if ($i == "Size:") s = $(i + 1) }
        END { out() }' "$1"
}
# stat of a path -> "<size> <mode> <uid> <gid>" in FST[n], n the path's number in
# $LOG.ix, or nothing when it is not there: a table in bash, not an awk per
# question, since three of those for each of 548 files cost 9 s of a build
# (PAD-1777). Numbered, not keyed by path: a Mac's bash 3.2 has no tables keyed by name
# (PAD-2173)
cat > "$LOG.ix" <<'PAD_IX_EOF'
@INDEX@
PAD_IX_EOF
fstix() { awk -F'\t' 'NR == FNR { ix[$1] = $2; next } ($1 in ix) { printf "%s\t%s\n", ix[$1], $2 }' "$LOG.ix" -; }
fstload() { FST=(); local i v; while IFS=$'\t' read -r i v; do FST[$i]=$v; done < "$LOG.fst"; }
cat > "$LOG.q" <<'PAD_STAT_EOF'
stats
@STATS@
PAD_STAT_EOF
dbgread "$LOG.q" "$LOG.st"
stparse "$LOG.st" | fstix > "$LOG.fst"
fstload
fb=$(awk -F: '/^Free blocks:/ { gsub(/ /, "", $2); print $2; exit }' "$LOG.st")
bs=$(awk -F: '/^Block size:/ { gsub(/ /, "", $2); print $2; exit }' "$LOG.st")
[ -n "$fb" ] && [ -n "$bs" ] || { echo "PAD_GROW_NOFS" >&2; exit 7; }
echo "PAD_GROW_BS $bs"
: > "$LOG.cmd"
: > "$LOG.ecmd"
need=0
'''

_PINNED_NEED = r'''v=${FST[@KTGT@]}; cur=${v%% *}; new=@SIZE@
d=$((new - ${cur:-0}))
if [ "$d" -gt 0 ]; then need=$((need + d))
echo "PAD_GROW_ITEM $d @REL@"; fi
'''

# a directory made here is answered by fst from then on, as a fresh stat would
_PINNED_MKDIR = r'''if [ -z "${FST[@KDIR@]}" ] && [ -n "${FST[@KUP@]}" ]; then
    set -- ${FST[@KUP@]}; printf -v dmode "%o" $((8#40000 | 8#$2))
    printf 'mkdir "%s"\nset_inode_field "%s" mode 0%s\nset_inode_field "%s" uid %s\nset_inode_field "%s" gid %s\n' \
        @DIR@ @DIR@ "$dmode" @DIR@ "$3" @DIR@ "$4" >> "$LOG.cmd"
    printf '%s\t%s %s %s %s\n' @KDIR@ 4096 "$2" "$3" "$4" >> "$LOG.fst"
    FST[@KDIR@]="4096 $2 $3 $4"
    echo "PAD_GROW_MKDIR "@DIR@
fi
'''

# PAD-2274: a file (or an emptied folder) the last build added and this one does
# not use comes off first, so its room is there for the copies; one that is not
# there is already what was asked for
_PINNED_FREED = r'''v=${FST[@KTGT@]}; v=${v%% *}; need=$((need - ${v:-0}))
'''

_PINNED_REMOVE = r'''if [ -n "${FST[@KTGT@]}" ]; then
    printf '@CMD@ "%s"\n' @TGT@ >> "$LOG.cmd"
    FST[@KTGT@]=
fi
'''

_PINNED_GONE = r'''if [ -n "${FST[@KTGT@]}" ]; then echo "PAD_GROW_STILL "@REL@ >&2; exit 6; fi
echo "PAD_GROW_GONE "@REL@
'''

_PINNED_SPACE = r'''avail=$((fb * bs))
if [ "$need" -gt "$avail" ]; then echo "PAD_GROW_ENOSPC need=$need avail=$avail" >&2; exit 3; fi
echo "PAD_GROW_SPACE need=$need avail=$avail"
'''

_PINNED_JOB = r'''old=${FST[@KTGT@]}
if [ -n "$old" ]; then
    set -- $old; mode=$2; uid=$3; gid=$4
    printf 'kill_file "%s"\nrm "%s"\n' @TGT@ @TGT@ >> "$LOG.cmd"
else
    par=${FST[@KPARENT@]}
    [ -n "$par" ] || { echo "PAD_GROW_NODIR "@REL@ >&2; exit 4; }
    set -- $par; mode=@NEWMODE@; uid=$3; gid=$4
fi
# debugfs prints a mode's permission bits only (0664); a FILE needs S_IFREG too
case "$mode" in 10????) ;; *) printf -v mode "%o" $((8#100000 | 8#$mode)) ;; esac
printf 'write "%s" "%s"\nset_inode_field "%s" mode 0%s\nset_inode_field "%s" uid %s\nset_inode_field "%s" gid %s\n' \
    @WSRC@ @TGT@ @TGT@ "$mode" @TGT@ "$uid" @TGT@ "$gid" >> "$LOG.cmd"
@ALLOC@'''

# A big file's blocks only (see grow_files_pinned): debugfs allocates them,
# fallocate's way, and sets the size; the bytes are written afterwards
_PINNED_ALLOC = r'''size=@SIZE@; nb=$(( (size + bs - 1) / bs ))
if [ "$nb" -gt 0 ]; then printf 'fallocate "%s" 0 %s\n' @TGT@ $((nb - 1)) >> "$LOG.cmd"; fi
printf 'set_inode_field "%s" size %s\n' @TGT@ "$size" >> "$LOG.cmd"
'''

# ...and its extents, read back once every job is in: ONE debugfs session
# lists every native file's extents (a session per file cost ~70 ms each over
# /mnt/c, and with every file past NATIVE_MIN native there are hundreds), then
# each file's part of that listing is said to the caller (PAD_GROW_EXT <job>
# <logical> <length> <physical>, in blocks) and marked written (fallocate
# leaves them unwritten, which read as zeros)
_PINNED_EXQ = r'''cat > "$LOG.exq" <<'PAD_EX_EOF'
@EXQ@
PAD_EX_EOF
dbgread "$LOG.exq" "$LOG.exo"
'''

_PINNED_EXTENTS = r'''t=@TGT@
PAD_EXT_CMD="debugfs: ex \"$t\"" awk '
    /^debugfs: / { on = ($0 == ENVIRON["PAD_EXT_CMD"]); next }
    !on { next }
    { gsub(/\/ +/, "/"); gsub(/ - +/, "-") }
    $1 ~ /^[0-9]+\/[0-9]+$/ { split($1, a, "/"); if (a[1] != a[2]) next
        split($3, l, "-"); split($4, p, "-"); print l[1], $5, p[1] }' "$LOG.exo" > "$LOG.x"
printf 'extent_open "%s"\n' "$t" >> "$LOG.ecmd"
while read -r L N P; do
    echo "PAD_GROW_EXT @I@ $L $N $P"
    printf 'goto_block %s\nreplace_node %s %s %s\n' "$L" "$L" "$N" "$P" >> "$LOG.ecmd"
done < "$LOG.x"
printf 'extent_close\n' >> "$LOG.ecmd"
'''

_PINNED_MARK = r'''if [ -s "$LOG.ecmd" ]; then
    drc=0; debugfs -w $Z2 -f "$LOG.ecmd" "$DEV" > "$LOG" 2>&1 || drc=$?
    bad=$(grep -Ev '^(debugfs|extent: |Overwriting existing filesystem|    e2undo |$)' "$LOG" || true)
    if [ -n "$bad" ] || [ "$drc" != 0 ]; then echo "PAD_GROW_DEBUGFS: exit $drc: $bad" >&2; exit 6; fi
fi
'''

# every job's commands in one session, then every size read back in another
_PINNED_WRITE = r'''drc=0; debugfs -w $Z1 -f "$LOG.cmd" "$DEV" > "$LOG" 2>&1 || drc=$?
bad=$(grep -Ev '^(debugfs|Allocated inode:|Overwriting existing filesystem|    e2undo |$)' "$LOG" || true)
if [ -n "$bad" ] || [ "$drc" != 0 ]; then echo "PAD_GROW_DEBUGFS: exit $drc: $bad" >&2; exit 6; fi
cat > "$LOG.q" <<'PAD_STAT_EOF'
@STATS@
PAD_STAT_EOF
dbgread "$LOG.q" "$LOG.st"
stparse "$LOG.st" | fstix > "$LOG.fst"
fstload
'''

_PINNED_CHECK = r'''v=${FST[@KTGT@]}; got=${v%% *}; want=@SIZE@
if [ "$got" != "$want" ]; then echo "PAD_GROW_SHORT "@REL@" $got/$want" >&2; exit 6; fi
echo "PAD_GROW_OK @I@ "@REL@
'''

_PINNED_TAIL = r'''rc=0; e2fsck -fy $Z3 "$DEV" > "$LOG" 2>&1 || rc=$?
[ -z "${PAD_Z:-}" ] || cp "$LOG" "$PAD_Z/fsck.log"
if [ "$rc" -gt 2 ]; then echo "PAD_GROW_FSCK rc=$rc" >&2; tail -n 20 "$LOG" >&2; exit 8; fi
echo "PAD_GROW_DONE fsck=$rc"
'''


def _run_b64(path):
    """The command that runs the base64 script at *path* with bash. A Mac's base64 takes
    ``-D`` on every macOS (``-d`` only from macOS 13), Linux's ``-d`` (PAD-2173)."""
    flag = "-D" if sys.platform == "darwin" else "-d"
    return "base64 %s < %s | bash" % (flag, shlex.quote(path))


def _stat_lines(paths):
    """debugfs ``stat`` commands for *paths*, each once, in order."""
    seen, out = set(), []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append('stat "%s"' % p)
    return "\n".join(out)


def _refuse_paths(jobs_exec, off):
    """:class:`Ext4GrowError` for a path debugfs has no way to take."""
    for rel, src in jobs_exec:
        if '"' in src or '"' in rel:
            raise Ext4GrowError("a path contains a double quote, which debugfs "
                                "cannot take: %s" % (src if '"' in src else rel))
        if "\n" in src or "\n" in rel:
            raise Ext4GrowError("a path contains a line break, which debugfs "
                                "cannot take: %r" % (src if "\n" in src else rel))
    for _cmd, rel in off:
        if '"' in rel or "\n" in rel:
            raise Ext4GrowError("a path debugfs cannot take: %r" % rel)


def _pinned_script(part_offset, jobs_exec, image_exec, epoch, native=(), sizes=None,
                   dev=None, new_mode=PINNED_NEW_MODE, remove=(), rmdirs=()):
    """The bash script :func:`grow_files_pinned` runs: one read-only debugfs
    session statting every path it needs (with the free-space ``stats``), a
    free-space check, every job's commands (kill_file/rm when the file
    exists, write, the old or stock mode/uid/gid) run in ONE ``debugfs -w``
    session, every size read back in one more and a ``PAD_GROW_OK`` marker
    per file, then one ``e2fsck -fy`` to reconcile the free counts debugfs
    leaves stale.  Every tool runs with the clock pinned to *epoch*.

    The jobs whose index is in *native* only get their blocks (allocated,
    sized and marked written, the extents said in ``PAD_GROW_EXT`` lines);
    :func:`grow_files_pinned` writes their bytes itself.  *sizes* (one a job,
    in bytes) are the sources' sizes as the caller sees them, said in the
    script rather than asked of ``stat`` file by file; without them it asks.
    *dev*, when given, is the shell word the script works on instead of the
    image at *part_offset* (PAD-1798's Linux-local copy).
    *remove* (files) and *rmdirs* (folders empty once those are gone) come off
    before anything is written, in the same session, a ``PAD_GROW_GONE`` marker
    each (PAD-2274)."""
    q = shlex.quote
    native = frozenset(native)

    def size(i, src):
        return str(int(sizes[i])) if sizes is not None else "$(wc -c < %s | tr -d ' ')" % q(src)
    off = [("rm", rel) for rel in remove] + [("rmdir", rel) for rel in rmdirs]
    _refuse_paths(jobs_exec, off)
    targets = ["/" + rel for _cmd, rel in off] + ["/" + rel for rel, _src in jobs_exec]
    looked = ["/" + rel for _cmd, rel in off]
    for rel, _src in jobs_exec:
        tgt = "/" + rel
        looked += [tgt, tgt.rsplit("/", 1)[0] or "/"]
        made = _makes_dir(rel)
        if made:
            looked += ["/" + made[0], "/" + made[1]]
    num = {}
    for p in looked:
        num.setdefault(p, len(num))

    def k(path):
        return str(num[path])
    out = [_PINNED_HEAD.replace("@EPOCH@", str(int(epoch))).replace(
        "@DEV@", dev or q("%s?offset=%d" % (image_exec, int(part_offset))))
        .replace("@STATS@", _stat_lines(looked))
        .replace("@INDEX@", "\n".join("%s\t%d" % (p, n) for p, n in num.items()))]
    for i, (rel, src) in enumerate(jobs_exec):
        out.append(_PINNED_NEED.replace("@KTGT@", k("/" + rel)).replace("@TGT@", q("/" + rel))
                   .replace("@SIZE@", size(i, src)).replace("@REL@", q(rel)))
    for cmd, rel in off:
        if cmd == "rm":
            out.append(_PINNED_FREED.replace("@KTGT@", k("/" + rel)))
    out.append(_PINNED_SPACE)
    for cmd, rel in off:
        out.append(_PINNED_REMOVE.replace("@KTGT@", k("/" + rel)).replace("@CMD@", cmd)
                   .replace("@TGT@", q("/" + rel)))
    for i, (rel, src) in enumerate(jobs_exec):
        tgt = "/" + rel
        made = _makes_dir(rel)
        if made:
            out.append(_PINNED_MKDIR.replace("@KDIR@", k("/" + made[0])).replace("@KUP@", k("/" + made[1]))
                       .replace("@DIR@", q("/" + made[0])))
        alloc = (_PINNED_ALLOC.replace("@TGT@", q(tgt)).replace("@SIZE@", size(i, src))
                 if i in native else "")
        out.append(_PINNED_JOB.replace("@ALLOC@", alloc)
                   .replace("@WSRC@", "/dev/null" if i in native else q(src))
                   .replace("@KTGT@", k(tgt))
                   .replace("@KPARENT@", k(tgt.rsplit("/", 1)[0] or "/"))
                   .replace("@TGT@", q(tgt))
                   .replace("@PARENT@", q(tgt.rsplit("/", 1)[0] or "/"))
                   .replace("@SRC@", q(src))
                   .replace("@REL@", q(rel))
                   .replace("@NEWMODE@", "%o" % new_mode))
    out.append(_PINNED_WRITE.replace("@STATS@", _stat_lines(targets)))
    for _cmd, rel in off:
        out.append(_PINNED_GONE.replace("@KTGT@", k("/" + rel)).replace("@REL@", q(rel)))
    if native:
        out.append(_PINNED_EXQ.replace("@EXQ@", "\n".join(
            'ex "/%s"' % jobs_exec[i][0] for i in sorted(native))))
    for i in sorted(native):
        out.append(_PINNED_EXTENTS.replace("@TGT@", q("/" + jobs_exec[i][0]))
                   .replace("@I@", str(i)))
    if native:
        out.append(_PINNED_MARK)
    last = {rel: i for i, (rel, _src) in enumerate(jobs_exec)}
    for i, (rel, src) in enumerate(jobs_exec):
        if last[rel] != i:
            # written again further down: only the last copy's size is there
            out.append('echo "PAD_GROW_OK %d "%s\n' % (i, q(rel)))
            continue
        out.append(_PINNED_CHECK.replace("@KTGT@", k("/" + rel)).replace("@TGT@", q("/" + rel))
                   .replace("@SIZE@", size(i, src)).replace("@REL@", q(rel))
                   .replace("@I@", str(i)))
    out.append(_PINNED_TAIL)
    return "".join(out)


# --------------------------------------------------------------------------
# PAD-2817: the same sessions without bash.  A Mac's Write of a card with menu
# rows ended at the script's first debugfs, and nothing said why.  The Mac has
# always grown its videos by starting the app's own debugfs itself
# (:func:`_grow_files_debugfs`), so there the pinned delivery does too: no
# shell, no awk, and no other debugfs that happens to be first on PATH.  The
# commands, their order, the checks and the PAD_GROW_ lines are the script's.
# --------------------------------------------------------------------------

#: The lines a debugfs writing session may print when all went well.
_DEBUGFS_QUIET = re.compile(r"(debugfs|Allocated inode:|Overwriting existing filesystem|    e2undo )")
#: ...and one that edits extents.
_DEBUGFS_QUIET_EXT = re.compile(r"(debugfs|extent: |Overwriting existing filesystem|    e2undo )")


def pinned_direct(platform=None):
    """Run debugfs from the app itself rather than through the bash script?  On a Mac,
    or when ``PAD_PINNED_DIRECT`` says so (1: yes, 0: never)."""
    v = os.environ.get("PAD_PINNED_DIRECT", "")
    if v in ("0", "1"):
        return v == "1"
    return (platform or sys.platform) == "darwin"


class _Sessions:
    """debugfs runs on *dev* with the clock pinned to *epoch*.  A run of commands goes in one
    session, from a command file; when debugfs cannot start that way, from its standard
    input; when it cannot do that either, a run a command.  The first READ settles which, so
    a writing session is never tried twice.  With *undo_dir* every writing run leaves its
    own undo file there."""

    WAYS = ("file", "stdin", "each")

    def __init__(self, tools, dev, epoch, undo_dir=None, log=None, timeout=3600):
        self.tools, self.dev, self.undo_dir = tools, dev, undo_dir
        self.log = log or (lambda *a, **k: None)
        self.timeout = timeout
        # no pager and no translation: the answers are read by program
        self.env = dict(os.environ, E2FSPROGS_FAKE_TIME=str(int(epoch)), E2FSCK_TIME=str(int(epoch)),
                        DEBUGFS_PAGER="__none__", PAGER="cat", LC_ALL="C")
        self.way = None
        self._undos = 0

    @property
    def one_session(self):
        """Can several commands share a session (an extent edit needs that)?"""
        return self.way != "each"

    def _undo(self):
        if not self.undo_dir:
            return []
        self._undos += 1
        return ["-z", os.path.join(self.undo_dir, "s%05d.undo" % self._undos)]

    def _start(self, argv, what, text=None):
        try:
            r = subprocess.run(argv, input=(text or "").encode("utf-8"), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=self.env, timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            raise Ext4GrowError("%s timed out after %ds" % (what, self.timeout)) from e
        except OSError as e:
            raise Ext4GrowError("%s could not be started: %s" % (what, e)) from e
        return (r.returncode, r.stdout.decode("utf-8", "replace"),
                r.stderr.decode("utf-8", "replace"))

    def _session(self, cmds, way, write, stop=True):
        """``(exit code, output, what it said on stderr)`` of *cmds* run the *way* named; a run
        a command ends at the first that fails, unless *stop* is off."""
        opts = [self.tools["debugfs"]] + (["-w"] if write else [])
        what = "debugfs (%s the card)" % ("writing" if write else "reading")
        text = "\n".join(cmds) + "\n"
        if way == "stdin":
            return self._start(opts + (self._undo() if write else []) + ["-f", "-", self.dev], what, text)
        if way == "file":
            import tempfile
            fd, tmp = tempfile.mkstemp(suffix=".cmd", prefix="pad_debugfs_")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(text.encode("utf-8"))
                return self._start(opts + (self._undo() if write else []) + ["-f", tmp, self.dev], what)
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        out, err = [], []
        for c in cmds:
            rc, o, e = self._start(opts + (self._undo() if write else []) + ["-R", c, self.dev], what)
            out.append("debugfs: %s\n%s\n" % (c, o))
            err.append(e)
            if stop and (rc != 0 or (write and self._bad(o + e, _DEBUGFS_QUIET))):
                return rc, "".join(out), "".join(err)
        return 0, "".join(out), "".join(err)

    @staticmethod
    def _bad(text, quiet):
        return [l for l in text.splitlines() if l.strip() and not quiet.match(l)]

    def read(self, cmds):
        """What debugfs answers to each of *cmds* (reading ones), in order."""
        for way in ((self.way,) if self.way else self.WAYS):
            rc, out, err = self._session(cmds, way, False)
            if rc == 0:
                self.way = way
                break
            said = err.strip() or out.strip()[-500:] or "it said nothing"
            self.log("The card tool (%s) stopped with exit code %d reading its commands from %s: %s"
                     % (self.tools["debugfs"], rc,
                        {"file": "a file", "stdin": "standard input"}.get(way, "its arguments"), said),
                     "warning")
        else:
            raise Ext4GrowError("PAD_GROW_DEBUGFS: reading the card, exit %d: %s" % (rc, said))
        parts, want = [], 0
        for line in out.splitlines():
            if want < len(cmds) and line == "debugfs: " + cmds[want]:
                parts.append([])
                want += 1
            elif parts:
                parts[-1].append(line)
        if want != len(cmds):
            raise Ext4GrowError("PAD_GROW_DEBUGFS: debugfs answered %d of %d questions: %s"
                                % (want, len(cmds), err.strip()))
        return ["\n".join(p) for p in parts]

    def write(self, cmds, quiet=_DEBUGFS_QUIET, strict=True):
        """Run *cmds*; :class:`Ext4GrowError` with debugfs's words when it complained (without
        *strict* they are only logged)."""
        if self.way is None:
            self.read(["stats -h"])
        rc, out, err = self._session(cmds, self.way, True, stop=strict)
        bad = self._bad(out + err, quiet)
        if rc != 0 or bad:
            why = "PAD_GROW_DEBUGFS: exit %d: %s" % (rc, "\n".join(bad or (out + err).splitlines()[-5:]))
            if strict:
                raise Ext4GrowError(why)
            self.log(why, "debug")

    def fsck(self):
        """``e2fsck -fy``; its exit code (2 or less) and what it printed."""
        rc, out, err = self._start([self.tools["e2fsck"], "-fy"] + self._undo() + [self.dev], "e2fsck")
        if self.undo_dir:
            with open(os.path.join(self.undo_dir, "fsck.log"), "w", encoding="utf-8") as f:
                f.write(out + err)
        if not 0 <= rc <= 2:
            raise Ext4GrowError("PAD_GROW_FSCK rc=%d\n%s"
                                % (rc, "\n".join((out + err).splitlines()[-20:])))
        return rc


def _stat_answer(text):
    """``(size, mode, uid, gid)`` from debugfs's answer to ``stat``, None when it found nothing."""
    mode = re.search(r"^Inode:.*\bMode:\s*([0-7]+)", text, re.M)
    who = re.search(r"^User:\s*(\d+)\s+Group:\s*(\d+)", text, re.M)
    size = re.search(r"^User:.*\bSize:\s*(\d+)", text, re.M)
    if not (mode and who and size):
        return None
    return int(size.group(1)), int(mode.group(1), 8), int(who.group(1)), int(who.group(2))


def _direct_tools():
    tools = _find_e2fsprogs()
    if tools is None:
        raise Ext4GrowUnavailable(
            "Can't write files on this system: e2fsprogs isn't installed (%s)."
            % E2FSPROGS_HINT["darwin" if sys.platform == "darwin" else "linux"])
    return tools


def _pinned_direct(dev, jobs, epoch, native=(), sizes=None, new_mode=PINNED_NEW_MODE,
                   remove=(), rmdirs=(), undo_dir=None, log=None, timeout=3600):
    """:func:`_pinned_script`'s work on *dev* (``image?offset=N``), done here: returns the
    lines the script would print, and raises :class:`Ext4GrowError` whose text is what a
    failed script leaves (its lines so far and the PAD_GROW_ one that says why).  Where the
    extents of a *native* job cannot be marked (a run a command) its bytes go through debugfs
    like any other's, said in a ``PAD_GROW_WHOLE`` line."""
    said = []
    try:
        _pinned_steps(said, _Sessions(_direct_tools(), dev, epoch, undo_dir, log, timeout), jobs,
                      frozenset(native), sizes, new_mode,
                      [("rm", r) for r in remove] + [("rmdir", r) for r in rmdirs])
    except Ext4GrowUnavailable:
        raise
    except Ext4GrowError as e:
        raise Ext4GrowError("\n".join(["%s" % e] + said)) from e
    return "\n".join(said) + "\n"


def _pinned_steps(said, run, jobs, native, sizes, new_mode, off):
    _refuse_paths(jobs, off)
    if sizes is None:
        sizes = [os.path.getsize(src) for _rel, src in jobs]
    looked = ["/" + rel for _cmd, rel in off]
    for rel, _src in jobs:
        looked += ["/" + rel, ("/" + rel).rsplit("/", 1)[0] or "/"]
        looked += ["/" + d for d in _makes_dir(rel) or ()]
    looked = list(dict.fromkeys(looked))

    def stat(paths):
        return [_stat_answer(a) for a in run.read(['stat "%s"' % p for p in paths])]
    head = run.read(["stats"] + ['stat "%s"' % p for p in looked])
    free = re.search(r"^Free blocks:\s*(\d+)", head[0], re.M)
    size = re.search(r"^Block size:\s*(\d+)", head[0], re.M)
    if not (free and size):
        raise Ext4GrowError("PAD_GROW_NOFS")
    bs, avail = int(size.group(1)), int(free.group(1)) * int(size.group(1))
    there = {p: _stat_answer(a) for p, a in zip(looked, head[1:])}
    said.append("PAD_GROW_BS %d" % bs)
    need = 0
    for (rel, _src), new in zip(jobs, sizes):
        d = new - (there["/" + rel] or (0,))[0]
        if d > 0:
            need += d
            said.append("PAD_GROW_ITEM %d %s" % (d, rel))
    need -= sum((there["/" + rel] or (0,))[0] for cmd, rel in off if cmd == "rm")
    if need > avail:
        raise Ext4GrowError("PAD_GROW_ENOSPC need=%d avail=%d" % (need, avail))
    said.append("PAD_GROW_SPACE need=%d avail=%d" % (need, avail))
    if native and not run.one_session:
        said += ["PAD_GROW_WHOLE %d" % i for i in sorted(native)]
        native = frozenset()

    cmds = []

    def owned(path, mode, uid, gid):
        cmds.extend(['set_inode_field "%s" mode 0%o' % (path, mode),
                     'set_inode_field "%s" uid %d' % (path, uid),
                     'set_inode_field "%s" gid %d' % (path, gid)])
    for cmd, rel in off:
        if there["/" + rel]:
            cmds.append('%s "/%s"' % (cmd, rel))
            there["/" + rel] = None
    for i, (rel, src) in enumerate(jobs):
        tgt = "/" + rel
        made = ["/" + d for d in _makes_dir(rel) or ()]
        if made and not there[made[0]] and there[made[1]]:
            _size, mode, uid, gid = there[made[1]]
            cmds.append('mkdir "%s"' % made[0])
            owned(made[0], 0o40000 | mode, uid, gid)
            there[made[0]] = (4096, mode, uid, gid)
            said.append("PAD_GROW_MKDIR " + made[0])
        if there[tgt]:
            _size, mode, uid, gid = there[tgt]
            cmds += ['kill_file "%s"' % tgt, 'rm "%s"' % tgt]
        else:
            parent = there[tgt.rsplit("/", 1)[0] or "/"]
            if not parent:
                raise Ext4GrowError("PAD_GROW_NODIR " + rel)
            mode, uid, gid = new_mode, parent[2], parent[3]
        cmds.append('write "%s" "%s"' % ("/dev/null" if i in native else src, tgt))
        # debugfs prints a mode's permission bits only; a FILE needs S_IFREG too
        owned(tgt, 0o100000 | mode, uid, gid)
        if i in native:
            nb = -(-sizes[i] // bs)
            if nb:
                cmds.append('fallocate "%s" 0 %d' % (tgt, nb - 1))
            cmds.append('set_inode_field "%s" size %d' % (tgt, sizes[i]))
    if cmds:
        run.write(cmds)

    targets = list(dict.fromkeys(["/" + rel for _cmd, rel in off] + ["/" + rel for rel, _s in jobs]))
    there = dict(zip(targets, stat(targets)))
    for _cmd, rel in off:
        if there["/" + rel]:
            raise Ext4GrowError("PAD_GROW_STILL " + rel)
        said.append("PAD_GROW_GONE " + rel)
    if native:
        order = sorted(native)
        marks = []
        for i, text in zip(order, run.read(['ex "/%s"' % jobs[i][0] for i in order])):
            marks.append('extent_open "/%s"' % jobs[i][0])
            for m in re.finditer(r"^\s*(\d+)/\s*(\d+)\s+\d+/\s*\d+\s+(\d+)\s*-\s*\d+\s+(\d+)\s*-\s*\d+\s+(\d+)",
                                 text, re.M):
                level, depth, first, block, count = (int(v) for v in m.groups())
                if level == depth:          # a leaf
                    said.append("PAD_GROW_EXT %d %d %d %d" % (i, first, count, block))
                    marks += ["goto_block %d" % first, "replace_node %d %d %d" % (first, count, block)]
            marks.append("extent_close")
        run.write(marks, _DEBUGFS_QUIET_EXT)
    last = {rel: i for i, (rel, _src) in enumerate(jobs)}
    for i, (rel, _src) in enumerate(jobs):
        # one written again further down: only the last copy's size is there
        got = there["/" + rel]
        if last[rel] == i and (got or (None,))[0] != sizes[i]:
            raise Ext4GrowError("PAD_GROW_SHORT %s %s/%d" % (rel, got[0] if got else "", sizes[i]))
        said.append("PAD_GROW_OK %d %s" % (i, rel))
    said.append("PAD_GROW_DONE fsck=%d" % run.fsck())


def _refuse_question_mark(image_path):
    if sys.platform != "win32" and "?" in image_path:
        # unix_io splits the device name on '?' for its offset= suffix.
        raise Ext4GrowError(
            "The image path contains a '?' (%s), which the ext4 tools can't "
            "open. Rename the file and try again." % image_path)


def partition_epoch(image_path, part_offset):
    """A fixed clock for a pinned delivery, taken from the stock card itself:
    the latest of the partition superblock's mount, write and check times.  The
    same original gives the same clock on every build, and no time e2fsck sees
    is later than it, so nothing reads as being in the future."""
    import struct
    with open(image_path, "rb") as f:
        f.seek(int(part_offset) + 1024)
        sb = f.read(1024)
    if len(sb) < 1024 or sb[0x38:0x3A] != b"\x53\xef":
        raise Ext4GrowError("no ext4 superblock at offset %d of %s"
                            % (part_offset, image_path))
    mtime, wtime = struct.unpack_from("<II", sb, 0x2C)
    lastcheck = struct.unpack_from("<I", sb, 0x40)[0]
    return max(mtime, wtime, lastcheck)


def grow_files_pinned(image_path, part_offset, jobs, epoch, log=None,
                      timeout=3600, remove=(), rmdirs=()):
    """:func:`grow_files` with every clock pinned to *epoch*, so the same jobs
    into the same original give the same bytes (item 149).  Same contract:
    returns how many files landed, in order; raises :class:`Ext4GrowError`
    (with ``grown``) or :class:`Ext4GrowNoSpace`.  Runs through e2fsprogs in the
    executor's Linux (PAD-Runtime on Windows) - no mount, no loop device.

    *remove* names files to take off the card first, *rmdirs* folders that are
    empty without them (PAD-2274); one that is not there is fine.  Returning at
    all means every one of them is gone."""
    log = log or (lambda *a, **k: None)
    missing = [rel for rel, src in jobs if not (src and os.path.isfile(src))]
    for rel in missing:
        log("Can't write %s onto the card: the prepared file is missing from "
            "the build's scratch space. This is a bug - please report it."
            % rel, "error")
    if missing:
        raise Ext4GrowError("%d prepared file(s) could not be found on disk "
                            "when it was time to copy them onto the card."
                            % len(missing))
    jobs = [(rel.lstrip("/"), src) for rel, src in jobs]
    jobbed = {rel for rel, _src in jobs}
    remove = [r for r in (p.strip("/") for p in remove) if r not in jobbed]
    rmdirs = [p.strip("/") for p in rmdirs]
    if not (jobs or remove or rmdirs):
        return 0
    _refuse_question_mark(image_path)
    direct = pinned_direct()
    ex = create_executor()
    ok, msg = _start_check(ex)
    if not ok:
        raise Ext4GrowUnavailable(
            "Can't write files on this system: %s. The affected file(s) keep "
            "their stock content on the card." % msg)
    image_exec = ex.to_exec_path(os.path.abspath(image_path))
    jobs_exec = [(rel, os.path.abspath(src) if direct else ex.to_exec_path(os.path.abspath(src)))
                 for rel, src in jobs]
    if remove:
        log("Taking %d file(s) the last build added off the card..." % len(remove), "info")
    if jobs:
        log("Writing %d file(s) onto the card with a fixed clock, so the next "
            "build of the same project is byte-identical..." % len(jobs), "info")
    native = _native_jobs(image_path, jobs) if _has_extents(image_path, part_offset) else ()
    sizes = [os.path.getsize(src) for _rel, src in jobs]
    out = None
    if not direct and _local_copy_wanted(image_path):
        out = _pinned_local(ex, image_path, part_offset, jobs_exec, epoch,
                            native, sizes, log, timeout, remove, rmdirs)
    script = _pinned_script(part_offset, jobs_exec, image_exec, epoch,
                            native=native, sizes=sizes, remove=remove, rmdirs=rmdirs)
    import tempfile
    b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
    fd, tmp = tempfile.mkstemp(suffix=".b64", prefix="pad_pinned_")
    try:
        os.write(fd, b64.encode("ascii"))
        os.close(fd)
        if direct:
            out = _pinned_direct("%s?offset=%d" % (os.path.abspath(image_path), int(part_offset)),
                                 jobs_exec, epoch, native=native, sizes=sizes, remove=remove,
                                 rmdirs=rmdirs, log=log, timeout=timeout)
        elif out is None:
            out = ex.run(_run_b64(ex.to_exec_path(tmp)),
                         timeout=timeout)
    except Ext4GrowUnavailable:
        raise
    except Exception as e:  # noqa: BLE001 - executor raises CommandError
        text = str(e)
        n_ok = text.count("PAD_GROW_OK ")
        if "PAD_GROW_NOCRYPT" in text:
            raise Ext4GrowUnavailable(
                "Can't grow files on an encrypted card on this system: its "
                "Linux (WSL2) has no %s. The affected file(s) keep their "
                "stock content on the card."
                % ("python3" if "no python3" in text else
                   "dm-crypt")) from e
        if "PAD_GROW_ENOSPC" in text:
            raise _no_space(text, grown=n_ok) from e
        raise Ext4GrowError("Couldn't write files:\n%s" % text,
                            grown=n_ok) from e
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    native = _still_native(native, out)
    if native:
        _write_native(image_path, part_offset, jobs, native, out)
    grown = out.count("PAD_GROW_OK ")
    for line in out.splitlines():
        if line.startswith("PAD_GROW_OK "):
            log("  wrote %s" % line.split(" ", 2)[-1], "info")
    log("Wrote %d file(s) with the clock fixed at %d (filesystem checked)."
        % (grown, int(epoch)), "success")
    return grown


# --------------------------------------------------------------------------
# PAD-1798: the script's sessions run against a Linux-local copy of the
# card's metadata.  Over 9p every block debugfs reads or writes is a round
# trip of about 0.4 ms, and the one write session of a 548-file Godzilla copy
# made tens of thousands of them (30 s of a 40 s script); on a local copy the
# whole script takes 2 s.  The metadata is read on the Windows side, where the
# image is a plain file (ext4_meta: 0.1 s), and goes to Linux as one stream;
# Linux unpacks it into a sparse file the size of the partition, runs the
# same script against it with an undo file for each writing session, and
# packs back every block those undo files name.  Only then is the card
# written: those blocks, whole, at their places.  Anything that goes wrong
# before that leaves the card untouched and the copy runs the old way.
# --------------------------------------------------------------------------

#: e2fsck lines a good local run may print: its passes, the free/directory
#: counts debugfs leaves stale, its summary and the undo notice.  Any other
#: line means it found something to mend, which on a local copy could be a
#: block the copy lacks, so the copy goes the old way instead.
_LOCAL_FSCK_OK = re.compile(
    r"(|Pass [1-5][A-Za-z]*: .*|Free (blocks|inodes) count wrong.*|"
    r"Directories count wrong for group.*|Fix\? yes|"
    r"Padding at end of (inode|block) bitmap is not set\.|"
    r".*\*\*\*\*\* FILE SYSTEM WAS MODIFIED \*\*\*\*\*|"
    r"\S+: \d+/\d+ files \(.*\), \d+/\d+ blocks|"
    r"Overwriting existing filesystem; this can be undone.*|\s+e2undo .*|"
    r"e2fsck \d[\d.]* \(.*\))")

_LOCAL_UNPACK = r"""
import struct, sys
src, dst = sys.argv[1], sys.argv[2]
with open(src, "rb") as f:
    h = f.read(28)
    if h[:8] != b"PADMETA1":
        sys.exit("not a pack")
    bs, size, n = struct.unpack_from("<IQQ", h, 8)
    runs = [struct.unpack("<QQ", f.read(16)) for _ in range(n)]
    with open(dst, "wb") as o:
        o.truncate(size)
        for a, c in runs:
            o.seek(a * bs)
            left = c * bs
            while left:
                b = f.read(min(left, 8 << 20))
                if not b:
                    sys.exit("the pack is cut short")
                o.write(b)
                left -= len(b)
print(bs)
"""

# every block an undo file names (e2fsprogs' E2UNDO02: a header, then key
# blocks of (block, crc, bytes) keys each followed by the keys' old bytes)
_LOCAL_PACKBACK = r"""
import glob, struct, sys
z, dst, bs = sys.argv[1], sys.argv[2], int(sys.argv[3])
blocks = set()
for u in sorted(glob.glob(z + "/*.undo")):
    d = open(u, "rb").read()
    if d[:8] != b"E2UNDO02":
        sys.exit("not an undo file: " + u)
    nkeys, _sup, koff, ubs, fbs = struct.unpack_from("<QQQII", d, 8)
    if ubs != bs or fbs != bs:
        sys.exit("undo block size %d/%d, filesystem %d" % (ubs, fbs, bs))
    pos, left, per = koff * ubs, nkeys, (ubs - 16) // 16
    while left > 0:
        if struct.unpack_from("<I", d, pos)[0] != 0xCADECADE:
            sys.exit("bad key block in " + u)
        n = min(left, per)
        data = pos + ubs
        for k in range(n):
            fsblk, _crc, size = struct.unpack_from("<QII", d, pos + 16 + 16 * k)
            blocks.update(range(fsblk, fsblk + -(-size // bs)))
            data += -(-size // ubs) * ubs
        left -= n
        pos = data
runs = []
for b in sorted(blocks):
    if runs and runs[-1][0] + runs[-1][1] == b:
        runs[-1][1] += 1
    else:
        runs.append([b, 1])
with open(z + "/fs.img", "rb") as f, open(dst, "wb") as o:
    o.write(b"PADMETA1" + struct.pack("<IQQ", bs, 0, len(runs)))
    o.write(b"".join(struct.pack("<QQ", a, c) for a, c in runs))
    for a, c in runs:
        f.seek(a * bs)
        o.write(f.read(c * bs))
print(len(blocks))
"""

_LOCAL_WRAP = r'''set -e
command -v python3 >/dev/null || { echo "PAD_LOCAL_NOPY" >&2; exit 90; }
PAD_Z=$(mktemp -d /var/tmp/pad_local_XXXXXX); export PAD_Z
trap 'rm -rf "$PAD_Z"' EXIT
bs=$(python3 -c @UNPACK@ @PACK@ "$PAD_Z/fs.img") || { echo "PAD_LOCAL_UNPACK" >&2; exit 91; }
base64 -d < @SCRIPT@ > "$PAD_Z/s.sh"
bash "$PAD_Z/s.sh"
sed 's/^/PAD_LOCAL_FSCKLOG /' "$PAD_Z/fsck.log"
n=$(python3 -c @PACKBACK@ "$PAD_Z" @BACK@ "$bs") || { echo "PAD_LOCAL_PACKBACK" >&2; exit 93; }
echo "PAD_LOCAL_BACK $n"
'''


def _local_copy_wanted(image_path):
    """Run the script on a Linux-local copy?  On Windows, for an image file
    (the executor's Linux reads it over 9p); ``PAD_PINNED_LOCAL=0`` says no."""
    return (sys.platform == "win32" and os.environ.get("PAD_PINNED_LOCAL") != "0"
            and os.path.isfile(image_path))


def _local_wrap(pack_exec, script_exec, back_exec):
    """The bash that builds the local copy from the pack at *pack_exec*, runs
    the base64'd script at *script_exec* on it, says e2fsck's log and packs
    the written blocks back to *back_exec* (paths as the executor sees them)."""
    q = shlex.quote
    return (_LOCAL_WRAP.replace("@UNPACK@", q(_LOCAL_UNPACK))
            .replace("@PACKBACK@", q(_LOCAL_PACKBACK))
            .replace("@PACK@", q(pack_exec)).replace("@SCRIPT@", q(script_exec))
            .replace("@BACK@", q(back_exec)))


def _local_fsck_odd(out):
    """The e2fsck lines of a local run's output that are not ones it prints
    after a good copy (see :data:`_LOCAL_FSCK_OK`)."""
    return [line[len("PAD_LOCAL_FSCKLOG "):] for line in out.splitlines()
            if line.startswith("PAD_LOCAL_FSCKLOG ")
            and not _LOCAL_FSCK_OK.fullmatch(line[len("PAD_LOCAL_FSCKLOG "):].rstrip())]


def apply_back(image_path, part_offset, back_path):
    """Write the blocks of the pack Linux wrote back into the image, whole, at
    their places; returns how many."""
    from . import ext4_meta
    bs, runs = ext4_meta.read_back(back_path)
    n = 0
    with open(image_path, "r+b") as img:
        for first, data in runs:
            img.seek(int(part_offset) + first * bs)
            img.write(data)
            n += len(data) // bs
        img.flush()
        os.fsync(img.fileno())
    return n


def _pinned_local(ex, image_path, part_offset, jobs_exec, epoch, native, sizes,
                  log, timeout, remove=(), rmdirs=()):
    """The pinned script on a Linux-local copy of the card's metadata, its
    written blocks put back in the card.  Returns the script's output, or
    ``None`` (the card untouched) when the copy must go the old way."""
    from . import ext4_meta
    import tempfile
    import time
    t0 = time.monotonic()
    paths = []

    def scratch(suffix):
        fd, p = tempfile.mkstemp(suffix=suffix, prefix="pad_pinned_")
        os.close(fd)
        paths.append(p)
        return p
    try:
        pack, back, sfile, wfile = (scratch(".pack"), scratch(".back"),
                                    scratch(".b64"), scratch(".sh"))
        try:
            _bs, nblk = ext4_meta.write_pack(image_path, part_offset, pack)
        except (ext4_meta.Ext4MetaUnsupported, OSError) as e:
            log("Copying onto the card the slower way: %s." % e, "info")
            return None
        script = _pinned_script(part_offset, jobs_exec, "", epoch, native=native,
                                sizes=sizes, dev='"$PAD_Z/fs.img"',
                                remove=remove, rmdirs=rmdirs)
        with open(sfile, "wb") as f:
            f.write(base64.b64encode(script.encode("utf-8")))
        with open(wfile, "wb") as f:
            f.write(_local_wrap(ex.to_exec_path(pack), ex.to_exec_path(sfile),
                                ex.to_exec_path(back)).encode("utf-8"))
        try:
            out = ex.run("bash %s" % shlex.quote(ex.to_exec_path(wfile)),
                         timeout=timeout)
        except Exception as e:  # noqa: BLE001 - executor raises CommandError
            text = str(e)
            log("Copying onto the card the slower way (%s)." % (
                "its Linux has no python3" if "PAD_LOCAL_NOPY" in text
                else "the local copy failed"), "info")
            log(text[-2000:], "debug")
            return None
        odd = _local_fsck_odd(out)
        if odd or "PAD_LOCAL_BACK " not in out:
            log("Copying onto the card the slower way (%s)." % (
                "the filesystem check wanted repairs: %s" % "; ".join(odd[:5])
                if odd else "no blocks came back"), "info")
            return None
        n = apply_back(image_path, part_offset, back)
        log("Updated the card's file records on a local copy: %d blocks read, "
            "%d written back, %.1f s." % (nblk, n, time.monotonic() - t0), "debug")
        return out
    finally:
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                pass


# --------------------------------------------------------------------------
# PAD-599: a big file's bytes written straight into the image.  debugfs
# writes a file a few blocks at a time, and on Windows every one of those
# writes crosses the 9p mount into the card image on the Windows drive: the
# 2 GB sound bank of a build with many long sounds took 75 of the copy's 100
# seconds.  For a file this big, debugfs only allocates its blocks (the
# same session, in the same order, so a build is still byte-identical to
# the next) and marks them written, and the bytes go in here, at the blocks
# its extents name, as fast as the drive takes them.
# --------------------------------------------------------------------------

#: a file at least this big has its bytes written by :func:`_write_native`.
#: PAD-1736: 64 KB, not 32 MB - debugfs writes ~22 MB/s over /mnt/c, so the
#: 546 files under 32 MB of a 45-bank Godzilla card (3.8 GB) took 174 s of
#: its copy; natively they take seconds.  Below this, the few bytes left go
#: with the debugfs session already open.
NATIVE_MIN = 64 << 10


def _has_extents(image_path, part_offset):
    """Whether the partition keeps its files in extents (ext4). A Spike 1 card's is ext3 or ext2 (PAD-2533): debugfs
    can't ``fallocate`` or ``extent_open`` a file there, so it writes every byte itself."""
    try:
        with open(image_path, "rb") as f:
            f.seek(part_offset + 1024 + 0x60)
            return bool(int.from_bytes(f.read(4), "little") & 0x40)
    except OSError:
        return True                                     # a device: _native_jobs answers for it


def _native_jobs(image_path, jobs):
    """The indexes of *jobs* whose bytes :func:`_write_native` writes: on
    Windows, into an image file (not a device), files of :data:`NATIVE_MIN`
    or more that are not written twice.  ``PAD_PINNED_NATIVE=0`` turns it
    off (debugfs writes every byte, as before PAD-599)."""
    if (sys.platform != "win32" or os.environ.get("PAD_PINNED_NATIVE") == "0"
            or not os.path.isfile(image_path)):
        return ()
    seen = {}
    for rel, _src in jobs:
        seen[rel] = seen.get(rel, 0) + 1
    out = []
    for i, (rel, src) in enumerate(jobs):
        try:
            big = os.path.getsize(src) >= NATIVE_MIN
        except OSError:
            big = False
        if big and seen[rel] == 1:
            out.append(i)
    return tuple(out)


def _still_native(native, out):
    """The *native* jobs whose bytes are still to be written: all but those debugfs wrote
    whole (``PAD_GROW_WHOLE``, :func:`_pinned_direct`)."""
    whole = {int(line.split()[1]) for line in out.splitlines() if line.startswith("PAD_GROW_WHOLE ")}
    return tuple(i for i in native if i not in whole)


def _native_extents(out):
    """``(block size, {job: [(logical, length, physical)]})`` from the script's
    ``PAD_GROW_BS`` / ``PAD_GROW_EXT`` lines."""
    bs, exts = None, {}
    for line in out.splitlines():
        f = line.split()
        if f[:1] == ["PAD_GROW_BS"] and len(f) == 2:
            bs = int(f[1])
        elif f[:1] == ["PAD_GROW_EXT"] and len(f) == 5:
            exts.setdefault(int(f[1]), []).append(
                tuple(int(v) for v in f[2:5]))
    if not bs:
        raise Ext4GrowError("the card's block size was not reported", grown=0)
    return bs, exts


def _write_native(image_path, part_offset, jobs, native, out):
    """Write each *native* job's source into the blocks the script's
    ``PAD_GROW_EXT`` lines name (the last block's tail zeroed).  Raises
    :class:`Ext4GrowError` when the extents do not cover the file exactly."""
    from . import sparse_card
    bs, exts = _native_extents(out)
    # PAD-2327: around the file cache where the drive takes it, several pieces at a time (what goes through the cache
    # is waited for at the flush: 6 GB of clips took 12 to 23 s of a build)
    puts = [(jobs[i][1], l * bs, int(part_offset) + p * bs, n * bs)
            for i in native for l, n, p in _covered(jobs, i, bs, exts)]
    done = sparse_card.direct_put(image_path, puts)
    with open(image_path, "r+b") as img:
        if not done:
            _write_native_into(img, part_offset, jobs, native, bs, exts)
        img.flush()
        os.fsync(img.fileno())


def _covered(jobs, i, bs, exts):
    """Job *i*'s extents in order; :class:`Ext4GrowError` when they do not cover its file exactly."""
    rel, src = jobs[i]
    want = -(-os.path.getsize(src) // bs)
    got = sorted(exts.get(i, ()))
    nxt = 0
    for lblk, n, _p in got:
        if lblk != nxt or n <= 0:
            break
        nxt += n
    if nxt != want or sum(n for _l, n, _p in got) != want:
        raise Ext4GrowError(
            "%s: its blocks on the card cover %d of its %d blocks"
            % (rel, nxt, want), grown=i)
    return got


def _write_native_into(img, part_offset, jobs, native, bs, exts):
    """:func:`_write_native`'s writes into the open *img* (PAD-2175: also an encrypted
    card's plaintext view, whose writes are encrypted on their way to the card)."""
    chunk = max(bs, (8 << 20) // bs * bs)
    for i in native:
        got = _covered(jobs, i, bs, exts)
        with open(jobs[i][1], "rb") as f:
            for lblk, n, pblk in got:
                f.seek(lblk * bs)
                img.seek(int(part_offset) + pblk * bs)
                left = n * bs
                while left:
                    data = f.read(min(chunk, left))
                    if len(data) < min(chunk, left):
                        # the file's end: the rest of its last block is zeros
                        data += b"\0" * (min(chunk, left) - len(data))
                    img.write(data)
                    left -= len(data)


# --------------------------------------------------------------------------
# PAD-2175: an encrypted (Stern Spike 3) card WITHOUT the kernel's dm-crypt.
# A Mac has no dm-crypt and a Linux desktop app no root to map one, so there
# the card's volume is opened in the app itself: every block e2fsprogs reads
# as metadata (ext4_meta) is decrypted into a sparse copy the size of the
# volume, debugfs and e2fsck change that copy with an undo file per session
# (PAD-1798's way of knowing what they wrote), and only the blocks those undo
# files name are encrypted back onto the card, each through the volume's own
# key (AES-XTS works sector by sector, so nothing else on the card changes).
# A big file's bytes go straight through the encrypting view (PAD-599's
# native write).  Until the e2fsck of the copy is clean the card is not
# touched.  PAD_LUKS_USERSPACE=1 takes this way on Windows too (0: never).
# --------------------------------------------------------------------------

def luks_userspace(platform=None):
    """Change files on an encrypted card in the app (this section) rather than
    through dm-crypt?  Where the debugfs route is (macOS, native Linux), or
    when ``PAD_LUKS_USERSPACE`` says so."""
    v = os.environ.get("PAD_LUKS_USERSPACE", "")
    if v in ("0", "1"):
        return v == "1"
    return uses_debugfs(platform)


def _luks_view(image_path, part_offset, luks, part_size, writable):
    """The volume's plaintext as a seekable file (spike3_card.GamesVolume):
    offset 0 is the filesystem's first byte; writes are encrypted onto the card."""
    from ..plugins.stern import spike3 as _s3, spike3_card
    f = _s3.open_card_file(image_path, writable)
    try:
        return spike3_card.GamesVolume.from_luks(f, part_offset, luks, part_size,
                                                 writable=writable)
    except Exception:
        f.close()
        raise


def _sparse_file(path, size):
    """An empty file of *size* bytes that takes no disk until written: on
    Windows (NTFS) only once it is marked sparse, else writing the last
    group's metadata would fill the whole volume's size with zeros first."""
    with open(path, "wb") as f:
        if sys.platform == "win32":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            done = wintypes.DWORD()
            if not ctypes.windll.kernel32.DeviceIoControl(
                    wintypes.HANDLE(msvcrt.get_osfhandle(f.fileno())),
                    0x900C4, None, 0, None, 0, ctypes.byref(done), None):  # FSCTL_SET_SPARSE
                raise OSError("could not make %s a sparse file" % path)
        f.truncate(int(size))


def undo_blocks(paths, bs):
    """Every filesystem block the e2fsprogs undo files at *paths* name (their
    E2UNDO02 key blocks; the same reading as the Linux-side pack-back)."""
    import struct
    blocks = set()
    for u in paths:
        # a key block at a time: a grown volume's undo file is gigabytes (PAD-2509)
        with open(u, "rb") as f:
            d = f.read(512)
            if d[:8] != b"E2UNDO02":
                raise Ext4GrowError("not an undo file: %s" % u)
            nkeys, _sup, koff, ubs, fbs = struct.unpack_from("<QQQII", d, 8)
            if ubs != bs or fbs != bs:
                raise Ext4GrowError("undo block size %d/%d, filesystem %d" % (ubs, fbs, bs))
            pos, left, per = koff * ubs, nkeys, (ubs - 16) // 16
            while left > 0:
                f.seek(pos)
                d = f.read(ubs)
                if len(d) < ubs or struct.unpack_from("<I", d, 0)[0] != 0xCADECADE:
                    raise Ext4GrowError("bad key block in %s" % u)
                n = min(left, per)
                data = pos + ubs
                for k in range(n):
                    fsblk, _crc, size = struct.unpack_from("<QII", d, 16 + 16 * k)
                    blocks.update(range(fsblk, fsblk + -(-size // bs)))
                    data += -(-size // ubs) * ubs
                left -= n
                pos = data
    return blocks


def _block_runs(blocks):
    runs = []
    for b in sorted(blocks):
        if runs and runs[-1][0] + runs[-1][1] == b:
            runs[-1][1] += 1
        else:
            runs.append([b, 1])
    return runs


def superblock_epoch(f, part_offset=0):
    """:func:`partition_epoch` of the filesystem at *part_offset* of the open *f*."""
    import struct
    f.seek(int(part_offset) + 1024)
    sb = f.read(1024)
    if len(sb) < 1024 or sb[0x38:0x3A] != b"\x53\xef":
        raise Ext4GrowError("no ext4 superblock in the card's games volume (wrong key?)")
    mtime, wtime = struct.unpack_from("<II", sb, 0x2C)
    return max(mtime, wtime, struct.unpack_from("<I", sb, 0x40)[0])


def _luks_local(image_path, part_offset, luks, part_size, make_script, log, timeout,
                after=None, resize=False, check=None):
    """Run the bash *make_script(view, z, ex)* returns (or, PAD-2817, call what it
    returns: a Mac's way, no bash) - its tools pointed at
    ``"$PAD_Z/fs.img"``, an undo file of each writing session and e2fsck's log
    in ``$PAD_Z`` - on a sparse decrypted copy of the volume's metadata, then
    encrypt every block the undo files name back onto the card; *after(view,
    out)* runs last, with the card's view still open (a native write).  *z* is
    the host folder ``$PAD_Z`` names.  With *resize* the copy is as long as the
    partition, not the filesystem on it, so the script can grow one to fill the
    other; *check(out)* may raise before anything is encrypted back.  Returns the
    script's output.  Raises :class:`Ext4GrowUnavailable` when the volume cannot be read this way, or
    :class:`Ext4GrowError` (the card untouched) when the script or the check fails."""
    from . import ext4_meta
    import glob
    import shutil
    import tempfile
    import time
    if luks.get("cipher", "aes-xts-plain64") != "aes-xts-plain64":
        raise Ext4GrowUnavailable(
            "Can't change files on this encrypted card: its volume uses %s, which the "
            "app does not open." % luks.get("cipher"))
    if not part_size:
        raise ValueError("an encrypted partition needs its size")
    ex = create_executor()
    ok, msg = _start_check(ex)
    if not ok:
        raise Ext4GrowUnavailable("Can't change files on this card on this system: %s." % msg)
    t0 = time.monotonic()
    z = pad_temp.mkdtemp(prefix="pad_luks_")
    view = _luks_view(image_path, part_offset, luks, part_size, writable=True)
    try:
        try:
            bs, size, runs = ext4_meta.metadata_runs(view, 0)
        except ext4_meta.Ext4MetaUnsupported as e:
            raise Ext4GrowUnavailable(
                "Can't change files on this encrypted card: its games volume is "
                "not one the app can read this way (%s)." % e) from None
        img = os.path.join(z, "fs.img")
        _sparse_file(img, max(size, view.size) if resize else size)
        nread = 0
        zero = bytes(bs)
        with open(img, "r+b") as o:
            for a, c in runs:
                view.seek(a * bs)
                left = c * bs
                o.seek(a * bs)
                while left:
                    chunk = view.read(min(left, 8 << 20))
                    if not chunk:
                        raise Ext4GrowError("the card ends inside its games volume")
                    if chunk.count(0) == len(chunk) and chunk == zero * (len(chunk) // bs):
                        o.seek(len(chunk), os.SEEK_CUR)      # a hole reads as zeros
                    else:
                        o.write(chunk)
                    left -= len(chunk)
                nread += c
        script = make_script(view, z, ex)
        sfile = os.path.join(z, "run.sh")
        if not callable(script):
            with open(sfile, "w", encoding="utf-8", newline="\n") as f:
                f.write(script)
        try:
            # run as root (sudo) on Linux, so its logs and undo files would be root's and
            # unreadable here: opened up when it ends (the folder itself stays private)
            out = script() if callable(script) else ex.run(
                "PAD_Z=%s; export PAD_Z; trap 'chmod -R a+rwX \"$PAD_Z\" 2>/dev/null' EXIT; bash %s"
                % (shlex.quote(ex.to_exec_path(z)),
                   shlex.quote(ex.to_exec_path(sfile))), timeout=timeout)
        except Ext4GrowError:
            raise
        except Exception as e:  # noqa: BLE001 - executor raises CommandError
            raise Ext4GrowError(str(e)) from e
        if check is not None:
            check(out)
        flog = os.path.join(z, "fsck.log")
        fsck = open(flog, encoding="utf-8", errors="replace").read() if os.path.isfile(flog) else ""
        odd = [line for line in fsck.splitlines()
               if not _LOCAL_FSCK_OK.fullmatch(line.rstrip())]
        if odd:
            raise Ext4GrowError(
                "The card's games volume did not check clean after the change, so the "
                "card was left as it was:\n%s" % "\n".join(odd[:20]))
        back = _block_runs(undo_blocks(sorted(glob.glob(os.path.join(z, "*.undo"))), bs))
        nback = 0
        with open(img, "rb") as src:
            for a, c in back:
                src.seek(a * bs)
                data = src.read(c * bs)
                if len(data) != c * bs:
                    raise Ext4GrowError("the volume copy ends before block %d" % a)
                view.seek(a * bs)
                view.write(data)
                nback += c
        if after is not None:
            after(view, out)
        view.flush()
        try:
            os.fsync(view._f.fileno())
        except (AttributeError, OSError, ValueError):
            pass
        log("Changed the card's encrypted games volume in the app: %d blocks read, %d "
            "written back, %.1f s." % (nread, nback, time.monotonic() - t0), "debug")
        return out
    finally:
        view.close()
        shutil.rmtree(z, ignore_errors=True)


#: The bash :func:`run_on_luks_debugfs` runs: the plan's debugfs commands in one
#: writing session, then e2fsck (both with an undo file), the clock pinned
_LUKS_PLAN = r'''set -e
export E2FSPROGS_FAKE_TIME=@EPOCH@ E2FSCK_TIME=@EPOCH@
DEV="$PAD_Z/fs.img"
command -v debugfs >/dev/null && command -v e2fsck >/dev/null || { echo "PAD_GROW_NOTOOLS debugfs/e2fsck" >&2; exit 5; }
drc=0; debugfs -w -z "$PAD_Z/w.undo" -f "$PAD_Z/plan.cmd" "$DEV" > "$PAD_Z/debugfs.log" 2>&1 || drc=$?
bad=$(grep -Ev '^(debugfs|Allocated inode:|Overwriting existing filesystem|    e2undo |$)' "$PAD_Z/debugfs.log" || true)
if [ -n "$bad" ] || [ "$drc" != 0 ]; then echo "PAD_GROW_DEBUGFS: exit $drc: $bad" >&2; exit 6; fi
rc=0; e2fsck -fy -z "$PAD_Z/f.undo" "$DEV" > "$PAD_Z/fsck.log" 2>&1 || rc=$?
if [ "$rc" -gt 2 ]; then echo "PAD_GROW_FSCK rc=$rc" >&2; tail -n 20 "$PAD_Z/fsck.log" >&2; exit 8; fi
echo "PAD_GROW_DONE fsck=$rc"
'''


def run_on_luks_debugfs(image_path, part_offset, plan, luks, part_size, log=None,
                        timeout=900):
    """PAD-2175: :func:`run_on_luks` without dm-crypt.  *plan(reader, to_exec, z)*
    reads the volume (an :class:`.ext4.Ext4Reader` over its plaintext) and returns
    ``(commands, said)``: debugfs commands (host paths turned by *to_exec*; *z* a
    host folder for any file they write) and the lines to add to the output when
    they are done.  A plan that refuses raises :class:`Ext4GrowError` (the card is
    untouched).  Returns the output."""
    from ..plugins.stern.ext4 import Ext4Reader
    log = log or (lambda *a, **k: None)
    said = []

    direct = pinned_direct()

    def make(view, z, ex):
        cmds, lines = plan(Ext4Reader(view, 0, view.size),
                           os.path.abspath if direct else ex.to_exec_path, z)
        for c in cmds:
            if "\n" in c:
                raise Ext4GrowError("a debugfs command spans lines: %r" % c)
        with open(os.path.join(z, "plan.cmd"), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(cmds) + "\n")
        said.extend(lines)
        if direct:
            run = _Sessions(_direct_tools(), os.path.join(z, "fs.img"), superblock_epoch(view), z,
                            log, timeout)

            def go():
                if cmds:
                    run.write(cmds)
                return "PAD_GROW_DONE fsck=%d\n" % run.fsck()
            return go
        return _LUKS_PLAN.replace("@EPOCH@", str(int(superblock_epoch(view))))
    out = _luks_local(image_path, part_offset, luks, part_size, make, log, timeout)
    return out + "".join(line + "\n" for line in said)


def run_on_luks_device(image_path, part_offset, steps, luks, part_size, log=None,
                       timeout=5400, check=None):
    """PAD-2509: run *steps(dev, undo, epoch)* - bash lines that change the UNMOUNTED
    ext4 *dev* names, as long as its whole partition - on the LUKS2 partition at
    *part_offset* of *image_path*, by whichever way this system has: dm-crypt, or a
    copy of the volume's metadata (where *undo* names the folder the steps leave
    their undo files in; None on the other way).  Returns the output, which
    *check(output)* judged (on the second way before the card is changed)."""
    log = log or (lambda *a, **k: None)
    if luks_userspace():
        def make(view, _z, _ex):
            return "\n".join(steps('"$PAD_Z/fs.img"', '"$PAD_Z"', superblock_epoch(view)))
        return _luks_local(image_path, part_offset, luks, part_size, make, log, timeout,
                           resize=True, check=check)
    with _luks_view(image_path, part_offset, luks, part_size, writable=False) as view:
        epoch = superblock_epoch(view)
    out = run_on_luks(image_path, part_offset,
                      lambda _to_exec: ["set +e"] + list(steps('"$NODE"', None, epoch)),
                      luks, part_size, timeout=timeout, mount=False)
    if check is not None:
        check(out)
    return out


def _grow_files_luks(image_path, part_offset, jobs, luks, part_size, log, timeout):
    """:func:`grow_files` onto an encrypted card without dm-crypt: the pinned
    script (:func:`_pinned_script`) on the volume's sparse copy, every file of
    :data:`NATIVE_MIN` or more written straight through the encrypting view."""
    sizes = [os.path.getsize(src) for _rel, src in jobs]
    seen = {}
    for rel, _src in jobs:
        seen[rel] = seen.get(rel, 0) + 1
    native = tuple(i for i, (rel, _src) in enumerate(jobs)
                   if sizes[i] >= NATIVE_MIN and seen[rel] == 1)
    log("Copying %d file(s) onto the card's encrypted games volume..." % len(jobs), "info")

    def make(view, z, ex):
        if pinned_direct():
            return lambda: _pinned_direct(
                os.path.join(z, "fs.img"), [(rel, os.path.abspath(src)) for rel, src in jobs],
                superblock_epoch(view), native=native, sizes=sizes, new_mode=LUKS_NEW_MODE,
                undo_dir=z, log=log, timeout=timeout)
        jobs_exec = [(rel, ex.to_exec_path(os.path.abspath(src))) for rel, src in jobs]
        return _pinned_script(0, jobs_exec, "", superblock_epoch(view), native=native,
                              sizes=sizes, dev='"$PAD_Z/fs.img"', new_mode=LUKS_NEW_MODE)

    def after(view, out):
        left = _still_native(native, out)
        if left:
            bs, exts = _native_extents(out)
            _write_native_into(view, 0, jobs, left, bs, exts)
    try:
        out = _luks_local(image_path, part_offset, luks, part_size, make, log, timeout,
                          after=after)
    except Ext4GrowError as e:
        text = str(e)
        if "PAD_GROW_ENOSPC" in text:
            raise _no_space(text, grown=0) from e
        if isinstance(e, Ext4GrowUnavailable):
            raise
        raise Ext4GrowError("Couldn't copy files onto the card:\n%s" % text, grown=0) from e
    grown = out.count("PAD_GROW_OK ")
    for line in out.splitlines():
        if line.startswith("PAD_GROW_OK "):
            log("  wrote %s" % line.split(" ", 2)[-1], "info")
    log("Copied %d file(s) onto the card's encrypted games volume (filesystem checked)."
        % grown, "success")
    return grown


_REMOVE_SCRIPT = r'''set -e
export E2FSPROGS_FAKE_TIME=@EPOCH@ E2FSCK_TIME=@EPOCH@
DEV=@DEV@
command -v debugfs >/dev/null && command -v e2fsck >/dev/null || { echo "PAD_GROW_NOTOOLS debugfs/e2fsck" >&2; exit 5; }
LOG=$(mktemp /var/tmp/pad_remove_XXXXXX)
trap 'rm -f "$LOG" "$LOG.cmd"' EXIT
cat > "$LOG.cmd" <<'PAD_RM_EOF'
@CMDS@
PAD_RM_EOF
debugfs -w -f "$LOG.cmd" "$DEV" > "$LOG" 2>&1 || true
rc=0; e2fsck -fy "$DEV" > "$LOG" 2>&1 || rc=$?
if [ "$rc" -gt 2 ]; then echo "PAD_GROW_FSCK rc=$rc" >&2; tail -n 20 "$LOG" >&2; exit 8; fi
echo "PAD_REMOVE_DONE fsck=$rc"
'''


def remove_paths(image_path, part_offset, paths, epoch, log=None, timeout=600):
    """Simon (2026-12-04, the card that carries its project): take *paths* (partition-relative, files, links and
    folders) off the ext4 partition at *part_offset* of *image_path* - files first, then folders deepest first - with
    the clock pinned to *epoch*, then check the filesystem. A path that is not there is skipped."""
    log = log or (lambda *a, **k: None)
    # a folder is said with a trailing "/" (kept: it decides rm or rmdir)
    paths = ["/" + p.strip("/") + ("/" if p.endswith("/") else "") for p in paths if p.strip("/")]
    if not paths:
        return 0
    for p in paths:
        if '"' in p or "\n" in p:
            raise Ext4GrowError("a path contains a character debugfs cannot take: %r" % p)
    files = [p for p in paths if not p.endswith("/")]
    dirs = sorted({p.rstrip("/") for p in paths if p.endswith("/")}, key=lambda d: -d.count("/"))
    cmds = ['rm "%s"' % p for p in files] + ['rmdir "%s"' % d for d in dirs]
    _refuse_question_mark(image_path)
    if pinned_direct():
        try:
            run = _Sessions(_direct_tools(), "%s?offset=%d" % (os.path.abspath(image_path), int(part_offset)),
                            epoch, log=log, timeout=timeout)
            there = run.read(['stat "%s"' % p for p in files + dirs])
            cmds = [c for c, a in zip(cmds, there) if "Inode:" in a]
            if cmds:
                run.write(cmds, strict=False)       # a folder that still holds something stays
            run.fsck()
        except Ext4GrowUnavailable:
            raise
        except Ext4GrowError as e:
            raise Ext4GrowError("Couldn't take files off the card:\n%s" % e) from e
        log("Took %d file(s) and %d folder(s) off the card." % (len(files), len(dirs)), "info")
        return len(files) + len(dirs)
    ex = create_executor()
    ok, msg = _start_check(ex)
    if not ok:
        raise Ext4GrowUnavailable("Can't change the card's files on this system: %s." % msg)
    image_exec = ex.to_exec_path(os.path.abspath(image_path))
    script = (_REMOVE_SCRIPT.replace("@EPOCH@", str(int(epoch)))
              .replace("@DEV@", shlex.quote("%s?offset=%d" % (image_exec, int(part_offset))))
              .replace("@CMDS@", "\n".join(cmds)))
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".b64", prefix="pad_remove_")
    try:
        os.write(fd, base64.b64encode(script.encode("utf-8")))
        os.close(fd)
        out = ex.run(_run_b64(ex.to_exec_path(tmp)), timeout=timeout)
    except Exception as e:  # noqa: BLE001 - executor raises CommandError
        raise Ext4GrowError("Couldn't take files off the card:\n%s" % e) from e
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    log("Took %d file(s) and %d folder(s) off the card." % (len(files), len(dirs)), "info")
    return len(files) + len(dirs)
