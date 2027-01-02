"""A machine's own logs, read off its SD card or SSD into one small zip (PAD-2689, PAD-2734).

A machine with no networking can't hand its logs over any other way, and a machine that froze has them only on its card.
The card is read, never written, and only the folder the machine keeps logs in (``/dump``) plus PAD's own records on the
settings partition, so it takes seconds, not the minutes a whole image does.

Which partition is ``/dump`` is read from the card's own mount table (``/etc/fstab``): partition 7 on a Spike 1 card, 6
on a Spike 2 card.  The zip is small enough to go with a problem report: a file over :data:`FILE_MAX` is left out (a
log gives its end), and ``contents.txt`` lists everything that was there, with what was left out.

The other makers (PAD-2734) have no ``/dump``: :data:`PLACES` says where each one's machine writes its logs.  Their mount
tables name partitions by label or UUID, or not at all, so a partition is known by what is on it: each path is looked for
as it is, and with the folder a partition is mounted on taken off its front.
"""
import fnmatch
import os
import posixpath
import re
import struct
import time
import zipfile
from dataclasses import dataclass

from . import ext4_journal
from .ext4_reader import Ext4Reader
from .partition_image import PartitionImage

FILE_MAX = 2 * 1024 * 1024
LOG_MAX = 64 * 1024 * 1024          # a log bigger than this is not even read for its end
FILES_MAX = 400
DEPTH_MAX = 6
#: where PAD's runtimes keep their own records when they are not in /dump
OWN = ("/padvm",)
#: the logs PAD's own code in the game writes: Spike 1, then custom modes on Spike 2
_OURS = re.compile(r"(padvm|padmode|mode)\.log")
_LOGGY = re.compile(r"\.(log|txt|out)(\.\d+|\.old)?$|^(syslog|messages|dmesg)(\.\d+)?$", re.I)
_FSTAB = re.compile(r"^/dev/(?:mmcblk\d+p|sd[a-z])(\d+)\s+(/\S*)", re.M)


#: a systemd journal is copied whole (part of one can't be opened), so it has its own limit
JOURNAL_MAX = 32 * 1024 * 1024
JOURNALS = "/var/log/journal"
#: folder links followed for one path (Rick and Morty's /game, a Spike 3 card's /dump)
HOPS_MAX = 4


@dataclass(frozen=True)
class Place:
    """Where one maker's machine keeps its logs, as paths on the running machine.

    *paths* may hold wildcards in any part, and end in ``**`` for a whole folder.  *mounts* are the folders a partition
    of its own may be mounted on.  *marks* are paths that only this maker's drive has: with none of them there, a drive
    out of some other computer is refused rather than searched."""
    paths: tuple
    marks: tuple
    mounts: tuple = ()
    journals: bool = False


_GODOT = "/home/pinball/.local/share/godot/app_userdata/*"
#: In step with the logs core.machine_care gets over the network (tests/test_pad2734_machine_logs.py), without those kept
#: in memory only.  Never a login log, a shell history or a Wi-Fi settings file.
PLACES = {
    # /data: the multi-boot menu's own log (PAD-2793), the last start's and the one before
    "spike3": Place(("/dump/**", "/connectivity/dump/**", "/data/padselect.log", "/data/padselect.log.1"),
                    ("/connectivity",), ("/connectivity", "/data")),
    "jjp": Place(("/jjpe/temp/*.log*", "/jjpe/gen1/padmodes/build.json", "/jjpe/gen1/padmodes/version.txt",
                  "/var/log/syslog", "/var/log/syslog.1", "/var/log/kern.log", "/var/log/Xorg.0.log", "/var/log/dmesg"),
                 ("/jjpe",), ("/jjpe/temp", "/jjpe/perm"), True),
    "pb": Place(("/mnt/log/*.log*", "/etc/pinball.conf",
                 "/game/*/pad/vm/padvm.log", "/game/*/pad/vm/pad_input_trace*", "/game/*/pad/vm/pad_game_settings/**",
                 "/game/padboot/*/pad/vm/padvm.log", "/game/padboot/*/pad/vm/pad_input_trace*",
                 "/game/padboot/*/pad/vm/pad_game_settings/**",      # PAD's boot menu: a folder a version
                 "/opt/game/*/pad/vm/padvm.log", "/opt/game/*/pad/vm/pad_input_trace*",
                 "/opt/game/*/pad/vm/pad_game_settings/**",
                 "/var/log/messages", "/var/log/messages.0", "/var/log/vidprog.log", "/var/log/Xorg.0.log"),
                ("/mnt/log/pinprog.log", "/game", "/opt/game"), ("/mnt/log", "/game", "/opt/game")),
    "dp": Place(("/home/dp/game/run.log", "/home/dp/game/logs/pad_input_trace*", "/home/dp/game/logs/pad_game_settings/**",
                 "/home/dp/game/*/pad/vm/padmodes.log", "/home/dp/.local/share/xorg/Xorg.0.log*", "/opt/pad_logs/**",
                 "/var/log/Xorg.0.log*", "/var/log/boot.log"),
                ("/home/dp", "/opt/run.sh", "/opt/pad_logs"), ("/home",), True),
    "spooky": Place(("/game/logs/*log", "/game/logs/*.txt", "/game/logs/pad_input_trace*", "/game/logs/pad_game_settings/**",
                     "/home/*/.config/unity3d/*/*/Player*.log", "/root/.config/unity3d/*/*/Player*.log",
                     "/home/*/.local/share/godot/app_userdata/*/logs/*.log", "/game/godot/app_userdata/*/logs/*.log",
                     "/game/media/pad_logs/**", "/game/log.txt", "/game/updatelog.txt", "/game/updatemon.log",
                     "/game/display.log"),
                    ("/game", "/home/game"), ("/game", "/home"), True),
    "ap": Place(("/game/log.txt*", "/game/xlog.txt", "/game/updatelog.txt", "/game/configure.txt",
                 "/game/logs/pad_input_trace*", "/game/logs/pad_game_settings/**", "/game/*/pad/padmodes.log",
                 "/game/pad/padmodes.log"),
                ("/game",), ("/game",), True),
    "bof": Place((_GODOT + "/logs/*.log", _GODOT + "/pad/pad_modes.log", _GODOT + "/pad/pad_input_trace*",
                  _GODOT + "/pad/pad_game_settings/**", "/home/pinball/log.txt", "/home/pinball/craze/nohup.out"),
                 ("/home/pinball", "/home/pinball/craze"), ("/home", "/home/pinball"), True),
    "cgc": Place(("/var/log/syslog*", "/var/log/messages*", "/var/log/kern.log*", "/var/log/boot.log*",
                  "/var/log/dmesg*", "/var/log/upstart/*.log"),
                 ("/emmc.img", "/emmc", "/data/emmc.img")),
    "pedretti": Place(("/home/pi/*.log", "/home/pi/pp/*.log"), ("/home/pi",), ("/home",), True),
}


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


class _Finder:
    """The files of a :class:`Place` on the partitions of *img*."""

    def __init__(self, img, place):
        self.img, self.place, self._dirs = img, place, {}
        self.parts = [p.index for p in img.partitions() if p.browsable]
        self.roots = {n for n in self.parts if {"etc", "usr"} <= {e.name for e in self._list(n, "/")}}

    def _list(self, part, folder):
        if (part, folder) not in self._dirs:
            try:
                self._dirs[part, folder] = self.img.list_dir(part, folder)
            except (OSError, ValueError):
                self._dirs[part, folder] = []
        return self._dirs[part, folder]

    def find(self, pattern, hops=0):
        """(partition, path on the machine, entry) for each file, folder or link *pattern* names."""
        for part in self.parts:
            yield from self._glob(part, "", "/", pattern.strip("/").split("/"), hops)
            if part in self.roots:              # mounted on /, never on a folder
                continue
            for mount in self.place.mounts:
                if pattern == mount:
                    continue
                if pattern.startswith(mount + "/"):
                    yield from self._glob(part, mount, "/", pattern[len(mount) + 1:].split("/"), hops)

    def _glob(self, part, mount, folder, names, hops):
        if names == ["**"]:
            for e in _walk(self.img, part, folder):
                yield part, mount + e.path, e
            return
        for e in self._list(part, folder):
            if not fnmatch.fnmatchcase(e.name, names[0]):
                continue
            if len(names) == 1:
                yield part, mount + e.path, e
            elif e.is_symlink:                  # the folder is elsewhere, on this partition or another
                if hops < HOPS_MAX and e.link_target:
                    to = "/" + posixpath.normpath(posixpath.join(mount + folder, e.link_target)).strip("/")
                    for at, name, hit in self.find("/".join([to] + names[1:]), hops + 1):
                        if name.startswith(to + "/"):       # named as the machine has it: /dump/mode.log
                            name = mount + e.path + name[len(to):]
                        yield at, name, hit
            elif e.is_dir:
                yield from self._glob(part, mount, e.path, names[1:], hops)

    def is_makers(self):
        return any(True for mark in self.place.marks for _hit in self.find(mark))

    def files(self):
        """Each log once: (partition, path on the machine, entry, the most of it that is copied, note)."""
        seen = set()
        for pattern in self.place.paths:
            for part, name, e in self.find(pattern):
                if not e.is_dir and not e.is_symlink and (part, e.path) not in seen:
                    seen.add((part, e.path))
                    yield part, name, e, FILE_MAX, ""
        if self.place.journals:
            yield from self._journals()

    def _journals(self):
        """The system journal being written and the one before it.  Only the newest set: a drive made from another
        machine's still holds the journals of the machine it came from."""
        sets = {}
        for part, name, e in self.find(JOURNALS + "/*/system*.journal"):
            if not e.is_dir and not e.is_symlink:
                sets.setdefault((part, posixpath.dirname(name)), []).append((name, e))
        newest = None
        for (part, _folder), found in sets.items():
            # "system.journal" is the open one; "system@<id>-<number>-<time>.journal" sort by their time, in hex
            found.sort(key=lambda f: (f[1].name == "system.journal", f[1].name.rsplit("-", 1)[-1]), reverse=True)
            when = self._written(part, found[0][1])
            if newest is None or when > newest[0]:
                newest = (when, part, found[:2])
        for name, e in newest[2] if newest else ():
            yield newest[1], name, e, JOURNAL_MAX, "open it on Linux with: journalctl --file"

    def _written(self, part, entry):
        """When the last line of a journal was written (its header's tail_entry_realtime); 0 when it can't be told."""
        if entry.size > JOURNAL_MAX:
            return 0
        try:
            head = (self.img.preview(part, entry.path, cap=JOURNAL_MAX) or b"")[:208]
        except Exception:                       # noqa: BLE001 - an unreadable journal is only not the newest
            return 0
        return struct.unpack_from("<Q", head, 192)[0] if len(head) >= 200 and head[:8] == b"LPKSHHRH" else 0


def _stern_files(img):
    """What a Stern Spike 1 or Spike 2 card keeps, as :meth:`_Finder.files` gives it."""
    at = mounts(img)
    if "/dump" not in at:
        raise CardLogsError("No machine logs were found: this card has no /dump partition. Pick a Stern Spike 1, Spike 2 "
                            "or Spike 3 card.")
    places = [("/dump", "/")]
    if "/data" in at:
        places += [("/data", own) for own in OWN]
    for mount, top in places:
        for e in _walk(img, at[mount], top):
            yield at[mount], mount + e.path, e, FILE_MAX, ""


def _maker_files(img, maker, label):
    if not any(p.browsable for p in img.partitions()):
        # a locked Spike 3 card says why in its own words
        why = getattr(img, "spike3_locked", "")
        raise CardLogsError("This Spike 3 card is locked: %s." % why.rstrip(".") if why else
                            "No logs can be read: nothing on this drive can be opened. Check that it is the drive the %s "
                            "machine runs from." % label)
    finder = _Finder(img, PLACES[maker])
    if not finder.is_makers():
        raise CardLogsError("This doesn't look like the drive out of a %s machine, so nothing was read from it. Pick the "
                            "drive the machine runs from." % label)
    return finder.files()


def collect(img, cancel=None, maker="", label=""):
    """([(name in the zip, bytes)], [line for contents.txt], whether PAD's own recorder has a log there).

    *maker* is a key of :data:`PLACES`; any other is a Stern Spike 1 or Spike 2 card."""
    # parity: dispatch, a Spike 3 card is told by the card itself, whichever Stern system is picked
    if getattr(img, "spike3", False):
        maker, label = "spike3", "Stern Spike 3"
    found = _maker_files(img, maker, label or maker) if maker in PLACES else _stern_files(img)
    files, lines, ours, used = [], [], False, set()
    for part, name, e, most, note in found:
        if cancel and cancel():
            return files, lines, ours
        loggy = most == FILE_MAX and bool(_LOGGY.search(e.name))
        if name in used:                        # a drive with two systems on it
            name = "/partition %d%s" % (part + 1, name)
        used.add(name)
        if not e.size:
            note = "empty"
        elif len(files) >= FILES_MAX:
            note = "left out: too many files"
        elif e.size > (LOG_MAX if loggy else most):
            note = "left out: too big"
        else:
            try:
                data = img.preview(part, e.path, cap=LOG_MAX) or b""
            except Exception as err:            # noqa: BLE001 - one bad file must not lose the others
                note = "could not be read: %s" % (str(err) or type(err).__name__)
            else:
                if len(data) > most:
                    data, note = data[-most:], "only its last %d bytes" % most
                files.append((name.lstrip("/"), data))
                ours = ours or bool(_OURS.match(e.name) and data)
        lines.append("%10d  %s%s" % (e.size, name, "  (%s)" % note if note else ""))
    return files, lines, ours


def _open(source, maker, keyfile):
    """*source* opened by its maker's own plugin (a Spike 3 card needs its key), and the maker's name."""
    from . import registry
    mfr = registry.get_manufacturer(maker) if maker else None
    if maker and mfr is None:                   # the elevated helper starts with no plugins loaded
        registry.load_plugins()
        mfr = registry.get_manufacturer(maker)
    if mfr is None:
        return PartitionImage(source, logical=True), ""
    return mfr.open_for_card_logs(source, keyfile), mfr.display


def save(source, zip_path, *, maker="", keyfile=None, log=None, progress=None, cancel=None):
    """The logs on *source* (a card or drive in a reader, or an image of one) into *zip_path*; the number of files in it.

    *maker* is the manufacturer's key; *keyfile* the path of the user's Spike 3 key file."""
    from .rawdevice import FlashCancelled, FlashError
    say = log or (lambda *_a: None)
    try:
        img, label = _open(source, maker, keyfile)
        with img:
            for reader in getattr(img, "_readers", {}).values():
                if isinstance(reader, Ext4Reader):      # switched off at the wall: the newest lines are in its journal
                    ext4_journal.replay(reader)
            files, lines, ours = collect(img, cancel, maker, label)
            looked = PLACES[maker].paths if maker in PLACES else ("/dump/**",)
    except CardLogsError as e:
        raise FlashError(str(e)) from None
    except (OSError, ValueError) as e:
        raise FlashError("The drive could not be read: %s" % (str(e) or type(e).__name__)) from None
    if cancel and cancel():
        raise FlashCancelled("Canceled.")
    part = zip_path + ".part"
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("contents.txt", "Read off the machine's drive %s\n\n%s\n" % (
                time.strftime("%Y-%m-%d %H:%M"),
                "\n".join(lines) or "The machine has written no logs. PAD looked for:\n\n" + "\n".join(looked)))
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
    say("Found %d log file%s." % (len(files), "" if len(files) == 1 else "s"), "info")
    # parity: the other makers' own modes keep their log under other names, and a drive without one is nothing to explain
    if not ours and maker in ("", "stern"):
        say("PAD's own machine log isn't on this card yet. It starts the first time the machine runs a card built with "
            "PAD's score feed or custom modes.", "info")
    return len(files)
