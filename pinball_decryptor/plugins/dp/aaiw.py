"""Alice's Adventures in Wonderland extraction.

AAIW ships as a Clonezilla USB *auto-installer* ``.img``:

    AAIW_x.xx_full_image.img            (MBR)
      partition 1  small SYSLINUX/FAT boot
      partition 2  ext4  ->  /pinball-image/   (Clonezilla backup of the SSD)
          sda1.vfat-ptcl-img.zst          (game ESP, 16 MB)
          sda2.ext4-ptcl-img.zst          (game root — the assets live here)

``sda2.ext4-ptcl-img.zst`` is a partclone-v2 native image, zstd-compressed.

* **In place (preferred).**  :class:`...core.clonezilla_image.BackupImage` reads
  the stick's ext4 and unpacks the backup as it goes, into one scratch file of
  its used blocks; the asset files are copied straight out of that.  Pure
  Python, no 7-Zip and no WSL (PAD-2662; it used to copy the partition, then
  the ``.zst``, then write the whole disk out).

* **WSL fallback.**  When that can't read the image, loop-mount it with the
  kernel ext4 driver via the executor and stream the assets out.
"""

import os
import shutil
import subprocess
import sys
import tarfile
import threading
from concurrent.futures import ThreadPoolExecutor

from ...core import partclone
from ...core.clonezilla_image import BackupCancelled, BackupImage
from ...core.executor import CommandError
from ...core.partition_image import host_name
from ...core.tar_utils import safe_member
from .formats import find_ext_partition
from .games import GAME_DB
from ...core import pad_temp

_OUTER_MNT = "/tmp/pad_aaiw_outer"
_INNER_MNT = "/tmp/pad_aaiw_inner"
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


# ---------------------------------------------------------------------------
# Preferred path: read in place
# ---------------------------------------------------------------------------

#: PAD-2516: the game program and the machine's start script, kept in the project's opt/ for custom modes (alice.py)
KEPT = ("opt/pinterface", "opt/run.sh")


def keep_program(executor, mounted, output_dir):
    """:data:`KEPT` out of the game's disk, mounted at *mounted*, into the project."""
    os.makedirs(os.path.join(output_dir, "opt"), exist_ok=True)
    for rel in KEPT:
        cat = executor.popen_binary(f"cat {mounted + '/' + rel!r}")
        try:
            data = cat.stdout.read()
        finally:
            cat.stdout.close()
            cat.wait()
        if data:
            with open(os.path.join(output_dir, *rel.split("/")), "wb") as out:
                out.write(data)


def movies(folder):
    """The .mov files under *folder*, as project paths."""
    return {os.path.relpath(os.path.join(r, f), folder).replace(os.sep, "/")
            for r, _d, fs in os.walk(folder) for f in fs if f.lower().endswith(".mov")}


def _clear(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.lexists(path):
        os.remove(path)


def _extract_in_place(img_path, output_dir, log, progress, cancel_cb):
    """The game's files out of the backup on the stick, which is unpacked as
    it is read (PAD-2662).  Bar: 80 parts reading, 20 parts copying."""
    subtree = GAME_DB["aaiw"]["asset_subtree"]
    cancel = cancel_cb or (lambda: False)

    def reading(done, total):
        pct = min(100, 100 * done // max(total, 1))
        progress(80 * pct // 100, 100, f"Reading the game's disk: {pct}%")

    def poll(*_a):
        if cancel():
            raise BackupCancelled()

    log("Reading the installer image...", "info")
    with BackupImage(img_path) as img:
        saved = [p for p in img.partitions()
                 if p.browsable and img.unpack_size(p.index)]
        if not saved:
            raise RuntimeError("No Linux partition backup inside the image: "
                               "not an AAIW Clonezilla installer.")
        part = max(saved, key=lambda p: img.unpack_size(p.index)).index
        poll()
        img.prepare(part, reading, cancel)
        try:
            top = img.list_dir(part, subtree)
        except (FileNotFoundError, NotADirectoryError):
            raise RuntimeError(
                f"Asset subtree {subtree} not present in the image.") from None

        log(f"Extracting {subtree.lstrip('/')} ...", "info")
        os.makedirs(output_dir, exist_ok=True)
        for entry in top:                   # an earlier Extract's files go
            _clear(os.path.join(output_dir, host_name(entry.name)))
        need = max(img.unpack_size(part), 1)

        def copied(count, size, _rel):
            progress(80 + min(19, 20 * size // need), 100,
                     f"Copied {count} files...")

        img.extract_tree(part, subtree, output_dir, progress=copied,
                         chunk_progress=poll, top_name=".")
        for rel in KEPT:
            out = os.path.join(output_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            try:
                img.extract_file(part, "/" + rel, out)
            except FileNotFoundError:
                continue

    n_files = sum(len(fs) for _, _, fs in os.walk(output_dir))
    progress(100, 100, "Done")
    log(f"Extracted {n_files} asset file(s).", "success")
    return n_files


# ---------------------------------------------------------------------------
# Fallback path: WSL loop-mount + stream
# ---------------------------------------------------------------------------

def _mount(executor, image_exec, exec_mount, offset=None):
    opts = "loop,ro" + (f",offset={offset}" if offset else "")
    executor.run(f"umount {exec_mount} 2>/dev/null; mkdir -p {exec_mount}",
                 timeout=20)
    executor.run(f"mount -o {opts} {image_exec!r} {exec_mount}", timeout=120)

    def cleanup():
        try:
            executor.run(f"umount {exec_mount} 2>/dev/null; true", timeout=20)
        except Exception:
            pass

    return cleanup


def _extract_via_wsl(img_path, output_dir, executor, log, progress, cancel_cb):
    subtree = GAME_DB["aaiw"]["asset_subtree"]
    part = find_ext_partition(img_path)
    if not part:
        raise RuntimeError(
            f"{os.path.basename(img_path)} has no MBR Linux partition — "
            f"this does not look like an AAIW installer image.")
    offset, _size = part
    img_exec = executor.to_exec_path(img_path)
    os.makedirs(output_dir, exist_ok=True)

    work = pad_temp.mkdtemp(prefix="pad_aaiw_")
    raw_host = os.path.join(work, "sda2.raw.img")
    raw_exec = executor.to_exec_path(raw_host)
    unmount_outer = unmount_inner = None
    try:
        progress(0, 4, "Mounting installer image...")
        log("Mounting Clonezilla carrier partition (WSL)...", "info")
        unmount_outer = _mount(executor, img_exec, _OUTER_MNT, offset=offset)
        img_dir_exec = f"{_OUTER_MNT}/pinball-image"
        try:
            listing = executor.run(
                f"ls {img_dir_exec}/ 2>/dev/null | grep 'ext4-ptcl-img.zst'",
                timeout=30)
        except CommandError:
            listing = ""
        names = [ln.strip() for ln in listing.splitlines() if ln.strip()]
        if not names:
            raise RuntimeError(
                "No ext4 partclone image found in pinball-image/.")
        src_exec = f"{img_dir_exec}/{names[0]}"
        log(f"  Found {names[0]}.", "info")

        progress(1, 4, "Reconstructing SSD image...")
        log("Reconstructing game SSD from partclone image...", "info")

        def blk_progress(done, total):
            progress(1, 4, f"Reconstructing: {100 * done // max(total, 1)}%")

        cat = executor.popen_binary(f"cat {src_exec!r}")
        try:
            partclone.restore_zst_fileobj(
                cat.stdout, raw_host, progress_cb=blk_progress,
                cancel_cb=cancel_cb, log_cb=log)
        finally:
            try:
                cat.stdout.close()
            except OSError:
                pass
            cat.wait()
        try:
            unmount_outer()
        finally:
            unmount_outer = None

        progress(2, 4, "Mounting game filesystem...")
        unmount_inner = _mount(executor, raw_exec, _INNER_MNT)
        try:
            executor.run(f'test -d "{_INNER_MNT}{subtree}"', timeout=20)
        except CommandError:
            raise RuntimeError(f"Asset subtree {subtree} not present.")

        progress(3, 4, "Copying assets...")
        log(f"Streaming {subtree} -> output...", "info")
        tar_proc = executor.popen_binary(
            f"tar cf - -C {_INNER_MNT}{subtree!r} .")
        n_files = 0
        try:
            with tarfile.open(fileobj=tar_proc.stdout, mode="r|") as tar:
                for member in tar:
                    if cancel_cb and cancel_cb():
                        raise RuntimeError("Canceled.")
                    if not (member.isfile() or member.isdir()):
                        continue
                    safe = safe_member(member, output_dir)
                    if safe is None:
                        continue
                    tar.extract(safe, output_dir, set_attrs=False)
                    if member.isfile():
                        n_files += 1
                        if n_files % 50 == 0:
                            progress(3, 4, f"Copied {n_files} files...")
        finally:
            try:
                tar_proc.stdout.close()
            except OSError:
                pass
            tar_proc.wait()
        keep_program(executor, _INNER_MNT, output_dir)

        progress(4, 4, "Done")
        log(f"Extracted {n_files} asset file(s).", "success")
        return n_files
    finally:
        if unmount_inner:
            unmount_inner()
        if unmount_outer:
            unmount_outer()
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------
# Optional ProRes -> H.264 conversion (AAIW uses ProRes .mov for alpha video,
# which most Windows players can't open).
# ---------------------------------------------------------------------------

def _convert_workers():
    """Clips converted side by side.  They are short and small, so one ffmpeg
    alone leaves most of the processor idle."""
    return max(1, min(8, (os.cpu_count() or 2) // 2))


def convert_movs_to_mp4(output_dir, log_cb=None, progress_cb=None,
                        cancel_cb=None):
    """Transcode every ``.mov`` under *output_dir* to a playable H.264 .mp4.

    AAIW stores some videos as Apple ProRes (for an alpha channel) which
    Windows' built-in players can't open.  Replaces each ``.mov`` with an
    ``.mp4``.  Returns ``(converted, failed)``.
    """
    from .cdmd import find_ffmpeg

    def log(t, level="info"):
        if log_cb:
            log_cb(t, level)

    ffmpeg = find_ffmpeg()
    movs = [os.path.join(r, f)
            for r, _d, fs in os.walk(output_dir)
            for f in fs if f.lower().endswith(".mov")]
    if not movs:
        return 0, 0
    if not ffmpeg:
        log("ffmpeg not found — leaving ProRes .mov files as-is "
            "(install ffmpeg to auto-convert them).", "warning")
        return 0, 0

    total = len(movs)
    log(f"Converting {total} ProRes video(s) to MP4...", "info")
    cancelled = threading.Event()

    def convert(mov):
        """True converted, False failed, None left alone after a cancel."""
        if cancelled.is_set():
            return None
        out = os.path.splitext(mov)[0] + ".mp4"
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-nostats", "-i", mov,
               "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
               "-c:v", "libx264", "-crf", "20", "-preset", "fast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", out]
        try:
            res = subprocess.run(cmd, stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=900,
                                 creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if res.returncode != 0 or not os.path.isfile(out):
            return False
        try:
            os.remove(mov)
        except OSError:
            pass
        return True

    ok = fail = 0
    # x264 is left to pick its own thread count: the clip's bytes depend on it.
    with ThreadPoolExecutor(_convert_workers()) as pool:
        for i, (mov, done) in enumerate(zip(movs, pool.map(convert, movs))):
            if done:
                ok += 1
            elif done is False:
                fail += 1
                log(f"  Failed to convert {os.path.basename(mov)}", "warning")
            if done is not None and progress_cb:
                progress_cb(i + 1, total, os.path.basename(mov))
            if cancel_cb and cancel_cb() and not cancelled.is_set():
                cancelled.set()
                log("ProRes conversion canceled.", "warning")
    log(f"Converted {ok}/{total} ProRes video(s) to MP4"
        + (f", {fail} failed." if fail else "."),
        "success" if ok else "warning")
    return ok, fail


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

def extract(img_path, output_dir, executor,
            display_name=None, log_cb=None, progress_cb=None, cancel_cb=None):
    """Extract the AAIW game asset subtree from a Clonezilla installer img.

    Reads the image in place; falls back to WSL when that can't.  Returns the
    number of files written to *output_dir*.
    """
    def log(t, level="info"):
        if log_cb:
            log_cb(t, level)

    def progress(c, t, d=""):
        if progress_cb:
            progress_cb(c, t, d)

    try:
        return _extract_in_place(img_path, output_dir, log, progress, cancel_cb)
    except BackupCancelled:
        raise RuntimeError("Canceled.") from None
    except (RuntimeError, ValueError, OSError, partclone.PartcloneError) as e:
        why = e
    ok, _msg = executor.check_available()
    if not ok:
        raise RuntimeError(str(why)) from why
    log(f"Couldn't read the image directly ({why}). Trying WSL...", "warning")
    return _extract_via_wsl(img_path, output_dir, executor,
                            log, progress, cancel_cb)
