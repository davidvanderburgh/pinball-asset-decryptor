"""A machine's own logs, read off its SD card into one small zip (PAD-2689).

A machine with no networking can't hand its logs over any other way, and a machine that froze has them only on its card.
The card is read, never written, and only the folder the machine keeps logs in (``/dump``) plus PAD's own records on the
settings partition, so it takes seconds, not the minutes a whole image does.

Which partition is ``/dump`` is read from the card's own mount table (``/etc/fstab``): partition 7 on a Spike 1 card, 6
on a Spike 2 card.  The zip is small enough to go with a problem report: a file over :data:`FILE_MAX` is left out (a
log gives its end), and ``contents.txt`` lists everything that was there, with what was left out.
"""
import os
import posixpath
import re
import time
import zipfile

from .partition_image import PartitionImage

FILE_MAX = 2 * 1024 * 1024
LOG_MAX = 64 * 1024 * 1024          # a log bigger than this is not even read for its end
FILES_MAX = 400
DEPTH_MAX = 6
#: where PAD's runtimes keep their own records when they are not in /dump
OWN = ("/padvm",)
#: the logs PAD's own code in the game writes: Spike 1, then custom modes on Spike 2
_OURS = re.compile(r"(padvm|padmode|mode)\.log")
_LOGGY = re.compile(r"\.(log|txt|out)(\.\d+)?$", re.I)
_FSTAB = re.compile(r"^/dev/(?:mmcblk\d+p|sd[a-z])(\d+)\s+(/\S*)", re.M)


class CardLogsError(Exception):
    """What stopped the read, in words for the user."""


def mounts(img):
    """{folder: partition index} from the first mount table on the card."""
    for p in img.partitions():
        if not p.browsable:
            continue
        try:
            path = "/etc/fstab"
            for e in img.list_dir(p.index, "/etc"):
                if e.name == "fstab" and e.is_symlink:      # Spike 1: a link into its system package
                    path = posixpath.normpath(posixpath.join("/etc", e.link_target))
            text = (img.preview(p.index, path) or b"").decode("latin-1")
        except (OSError, ValueError):                   # not this partition
            continue
        found = {m.group(2).rstrip("/") or "/": int(m.group(1)) - 1 for m in _FSTAB.finditer(text)}
        if found:
            return found
    return {}


def _walk(img, part, path, depth=0):
    try:
        entries = img.list_dir(part, path)
    except (OSError, ValueError):
        return
    for e in entries:
        if e.is_symlink or e.name == "lost+found":
            continue
        if e.is_dir:
            if depth < DEPTH_MAX:
                yield from _walk(img, part, e.path, depth + 1)
        else:
            yield e


def collect(img, cancel=None):
    """([(name in the zip, bytes)], [line for contents.txt], whether PAD's own recorder has a log there)."""
    at = mounts(img)
    if "/dump" not in at:
        raise CardLogsError("No machine logs were found: this card has no /dump partition. Pick a Stern Spike 1 or "
                            "Spike 2 card.")
    places = [("/dump", "/")]
    if "/data" in at:
        places += [("/data", own) for own in OWN]
    files, lines, ours = [], [], False
    for mount, top in places:
        for e in _walk(img, at[mount], top):
            if cancel and cancel():
                return files, lines, ours
            name, note = mount + e.path, ""
            loggy = bool(_LOGGY.search(e.name))
            if not e.size:
                note = "empty"
            elif len(files) >= FILES_MAX:
                note = "left out: too many files"
            elif e.size > (LOG_MAX if loggy else FILE_MAX):
                note = "left out: too big"
            else:
                try:
                    data = img.preview(at[mount], e.path, cap=LOG_MAX) or b""
                except Exception as err:                # noqa: BLE001 - one bad file must not lose the others
                    note = "could not be read: %s" % (str(err) or type(err).__name__)
                else:
                    if len(data) > FILE_MAX:
                        data, note = data[-FILE_MAX:], "only its last %d bytes" % FILE_MAX
                    files.append((name.lstrip("/"), data))
                    ours = ours or (_OURS.match(e.name) and bool(data))
            lines.append("%10d  %s%s" % (e.size, name, "  (%s)" % note if note else ""))
    return files, lines, ours


def save(source, zip_path, *, log=None, progress=None, cancel=None):
    """The logs on *source* (a card in a reader, or a card image) into *zip_path*; the number of files in it."""
    from .rawdevice import FlashCancelled, FlashError
    say = log or (lambda *_a: None)
    try:
        with PartitionImage(source, logical=True) as img:
            files, lines, ours = collect(img, cancel)
    except CardLogsError as e:
        raise FlashError(str(e)) from None
    except (OSError, ValueError) as e:
        raise FlashError("The card could not be read: %s" % (str(e) or type(e).__name__)) from None
    if cancel and cancel():
        raise FlashCancelled("Canceled.")
    part = zip_path + ".part"
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("contents.txt", "Read off the card %s\n\n%s\n" % (
                time.strftime("%Y-%m-%d %H:%M"), "\n".join(lines) or "The machine has written no logs."))
            for name, data in files:
                z.writestr(name, data)
        os.replace(part, zip_path)
    except OSError as e:
        raise FlashError("The zip could not be saved: %s" % e) from None
    finally:
        if os.path.exists(part):
            os.remove(part)
    if progress:
        progress(1, 1, "")
    say("Found %d log file%s on the card." % (len(files), "" if len(files) == 1 else "s"), "info")
    if not ours:
        say("PAD's own machine log isn't on this card yet. It starts the first time the machine runs a card built with "
            "PAD's score feed or custom modes.", "info")
    return len(files)
