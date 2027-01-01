#!/bin/bash
# savepic.sh - the small picture of the screen in a save-state slot (PAD-2723).
#
#   savepic.sh ask <dump dir>                 have the renderer draw one (never waits)
#   savepic.sh keep <dump dir> <slot dir>     put the one it drew in the slot
#   savepic.sh put <picture> <slot dir>       the same with a picture made elsewhere
#   savepic.sh record <slot dir> <name>       the slot's line for a list: pic|name|jpg|base64
#
# IT NEVER FAILS A SAVE. A slot without a picture is a slot without a picture:
# every path out of here is exit 0, and nothing is said.
#
# The picture goes in AFTER the slot is packed, so it lies beside slot.meta where
# a list can read it, and a load never touches it. It is deleted with the slot.
set -u

pic_put() {     # pic_put <picture> <slot dir>
    local src=$1 d=$2 t=$2/.slot.pic.$$
    [ -s "$src" ] && [ -d "$d" ] || return 0
    rm -f "$d/slot.jpg" "$d/slot.png"
    if command -v ffmpeg >/dev/null 2>&1 &&
       ffmpeg -v error -y -i "$src" -vf "scale='min(320,iw)':-2" -q:v 4 -frames:v 1 -f mjpeg "$t" \
            < /dev/null 2>/dev/null && [ -s "$t" ]; then
        mv -f "$t" "$d/slot.jpg"
    # No ffmpeg: the renderer's PNG is not compressed (~170 KB), so squeeze it.
    elif python3 - "$src" "$t" 2>/dev/null <<'PY' && [ -s "$t" ]; then
import struct, sys, zlib
b = open(sys.argv[1], "rb").read()
assert b[:8] == b"\x89PNG\r\n\x1a\n"
out, idat, at = [], b"", 8
while at < len(b):
    n, kind = struct.unpack(">I4s", b[at:at + 8])
    if kind == b"IDAT":
        idat += b[at + 8:at + 8 + n]
    else:
        out.append((kind, b[at + 8:at + 8 + n]))
    at += 12 + n
out.insert(len(out) - 1, (b"IDAT", zlib.compress(zlib.decompress(idat), 9)))
with open(sys.argv[2], "wb") as f:
    f.write(b[:8])
    for kind, data in out:
        f.write(struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
PY
        mv -f "$t" "$d/slot.png"
    fi
    rm -f "$t"
}

case "${1:-}" in
ask)
    rm -f "${2:?}/glthumb.png" "$2/glthumb.req" 2>/dev/null
    : > "$2/glthumb.req" 2>/dev/null
    # the renderer is the desktop user's on a run from the app, and unlinks it
    chmod 666 "$2/glthumb.req" 2>/dev/null
    ;;
keep)
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        [ -s "${2:?}/glthumb.png" ] && break
        [ -e "$2/glthumb.req" ] || break        # answered, and there is none
        sleep 0.1
    done
    pic_put "$2/glthumb.png" "${3:?}"
    rm -f "$2/glthumb.req" 2>/dev/null          # the picture stays: the playfield window reads it
    ;;
put)
    pic_put "${2:?}" "${3:?}"
    ;;
record)
    for e in jpg png; do
        f=${2:?}/slot.$e
        [ -s "$f" ] && [ "$(stat -c %s "$f" 2>/dev/null || echo 999999)" -lt 200000 ] || continue
        printf 'pic|%s|%s|%s\n' "${3:?}" "$e" "$(base64 -w0 "$f")"
        break
    done
    ;;
esac
exit 0
