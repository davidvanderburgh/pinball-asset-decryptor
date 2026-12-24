#!/bin/bash
# rec_games.sh - the games the emulator recorded, as one zip on stdout (PAD-2353).
#
#   bash rec_games.sh [files per rig, 40]
#
# The flight recorder writes each game an emulator plays to its rig's /dump/pad_history. They stay there when the
# run ends, so this looks at every rig of this Linux, playing or not, Spike 2's and Spike 3's, and packs each one's
# newest recordings with what the timeline shows beside them. core/game_timeline.py (from_rigs) reads the zip:
#
#   <rig>/dump/...                  as a logs zip has it: pad_history, mode.log*, pad_health*, pad_crashes
#   <rig>/tables/<title>/*.txt      the switch and coil names (<title> is "game" on a Spike 3 rig: its one game's)
#
# <rig> is "spike2-0" (the ordinary rig), "spike2-N" (slot N) or "spike3-N". It reads only; nothing is started,
# mounted or taken, so a game that is being played goes on undisturbed.
RIG=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PAD_SLOT= PAD_ROOT=
. "$RIG/padpath.sh" >&2
exec python3 - "$PAD_HOME" "${1:-40}" <<'PY'
import io, os, re, sys, zipfile
home, most = sys.argv[1], max(1, int(sys.argv[2]))
s3 = os.environ.get("PAD_S3_SLOTS") or "/var/tmp/pad-s3"
NAME = re.compile(r"^\d+-\d+\.(rec|cut|part)$")
LOG_MAX = 4 << 20                   # the end of a mode log is what covers the newest games


def numbered(folder, pattern):
    try:
        got = [(int(m.group(1)), os.path.join(folder, n)) for n in os.listdir(folder)
               for m in [re.match(pattern, n)] if m]
    except OSError:
        return []
    return sorted(got)


# a slot's own files are its overlay's upper layer: there while the slot is unmounted too
rigs = [("spike2-0", os.path.join(home, "spike2root", "dump"), "")]
rigs += [("spike2-%d" % n, os.path.join(d, "upper", "dump"), "")
         for n, d in numbered(os.path.join(home, "padslots"), r"^(\d+)$")]
rigs += [("spike3-%d" % n, os.path.join(d, "connectivity.up", "dump"), os.path.join(d, "tables", "game"))
         for n, d in numbered(s3, r"^slot(\d+)$")]
out = io.BytesIO()
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
    def put(path, name, tail=0):
        try:
            if not os.path.isfile(path):
                return
            with open(path, "rb") as f:
                if tail and os.path.getsize(path) > tail:
                    f.seek(-tail, 2)
                    f.readline()
                z.writestr(name, f.read())
        except (OSError, ValueError):
            pass                    # one file that can't be read never stops the rest

    def listing(folder):
        try:
            return os.listdir(folder)
        except OSError:
            return []
    for rig, dump, tables in rigs:
        names = sorted((n for n in listing(os.path.join(dump, "pad_history")) if NAME.match(n)),
                       key=lambda n: (int(n.split("-")[0]), n))
        if not names:
            continue
        for n in names[-most:]:
            put(os.path.join(dump, "pad_history", n), "%s/dump/pad_history/%s" % (rig, n))
        for n in ("mode.log.3", "mode.log.2", "mode.log.1", "mode.log", "pad_health.1", "pad_health"):
            put(os.path.join(dump, n), "%s/dump/%s" % (rig, n), LOG_MAX)
        for n in sorted(n for n in listing(os.path.join(dump, "pad_crashes")) if re.match(r"^crash-\d+\.txt$", n))[-20:]:
            put(os.path.join(dump, "pad_crashes", n), "%s/dump/pad_crashes/%s" % (rig, n))
        sets = [("game", tables)] if tables else [(t, os.path.join(dump, "tables", t))
                                                  for t in listing(os.path.join(dump, "tables"))]
        for title, d in sets:
            for n in ("switch_list.txt", "device_xy.txt", "node_ident.txt"):        # what flight_record.names reads
                put(os.path.join(d, n), "%s/tables/%s/%s" % (rig, title, n))
sys.stdout.buffer.write(out.getvalue())
PY
