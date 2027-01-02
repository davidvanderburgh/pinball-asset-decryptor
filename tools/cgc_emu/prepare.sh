#!/bin/bash
# prepare.sh <card.img> - take a Chicago Gaming card image apart into the
# build cache the rig runs from, and print the build's path.
#
#   stdout:  build=<path>      last line on success
#   exit:    0 ok, 2 bad args, 3 no space, 4 not a title this rig runs,
#            5 unpack failed
#
# A CGC card (the "...Installer.img" CGC publishes, or a dump of a card) is
# an SD image with a partition that holds /emmc.img (/opt/pinstall/emmc.img
# on Cactus Canyon 1.1.7's one-partition installer) - the image the
# installer writes to the BeagleBone's eMMC - and that image's second
# partition is the game's Debian 7 (armhf).  Both are mounted READ-ONLY on
# loop devices, one inside the other, so nothing the size of either is
# ever copied: only
#
#   <build>/<emumm|pin>/   the game folder (/home/debian/<program>, or
#                          /opt/<program> on Cactus Canyon 1.1.7): the
#                          program, the Williams ROM, CGC's art and sounds
#                          (pin: Cactus Canyon's Z5 engine, ccdata/)
#   <build>/sysroot/       the machine's own libraries the program loads
#                          (glibc 2.13, SDL 1.2, libdrm...) - qemu-arm's -L
#   <build>/names.json     the ROM's switch / coil names (cgcroms.py)
#   <build>/.pad_*         title, program, $CGC_BALLS, the source image
#
# The build is named after the image and keyed by its size + mtime, so the
# same card starts at once the next time.  The image is only read.  Run as
# root (loop devices).
set -u
. "$(dirname "$0")/cgcpath.sh"
IMG=${1:-}
[ -n "$IMG" ] && [ -f "$IMG" ] || { echo "usage: prepare.sh <card.img>" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "prepare.sh: run as root (it mounts the image read-only)" >&2; exit 2; }

# The card is mounted in a mount namespace of its own: a game that started
# meanwhile used to copy these mounts into ITS namespace (run_game.sh's
# unshare), and they stayed busy there after this script was done with them.
# It also means a killed run leaves nothing mounted.
if [ -z "${CGC_PREP_NS:-}" ]; then
    export CGC_PREP_NS=1
    exec unshare -m --propagation private bash "$0" "$@"
fi

name=$(basename "$IMG" .img | tr -c 'A-Za-z0-9_\n-' '_')
key=$(stat -c '%s-%Y' "$IMG" | md5sum | cut -c1-8)
DEST=$CGC_CACHE/$name-$key
# One start unpacks at a time; a second one of the same build waits and finds it done (PAD-2805).
mkdir -p "$CGC_CACHE"
exec 9<"$CGC_CACHE"
flock -w 3600 9 || { echo "prepare.sh: another start is still unpacking" >&2; exit 3; }
if [ -f "$DEST/.complete" ]; then
    touch "$DEST/.complete"
    echo "build=$DEST"
    exit 0
fi

M=$(mktemp -d /tmp/cgcprep.XXXXXX)
# Innermost first: the eMMC's loop device holds a file on the outer mount.
# Never rm -r here: a mount that would not come off is the card itself.
cleanup() {
    mountpoint -q "$M/game" && umount "$M/game"
    mountpoint -q "$M/outer" && umount "$M/outer"
    rmdir "$M/game" "$M/outer" "$M" 2>/dev/null
}
trap cleanup EXIT
mkdir -p "$M/outer" "$M/game"

# <file> -> "<offset> <size>" of each Linux (0x83) partition in its MBR
parts() {
    python3 - "$1" <<'EOF'
import struct, sys
with open(sys.argv[1], "rb") as f:
    mbr = f.read(512)
if mbr[510:512] == b"\x55\xaa":
    for i in range(4):
        e = mbr[0x1BE + 16 * i:0x1CE + 16 * i]
        start, count = struct.unpack("<II", e[8:16])
        if e[4] == 0x83 and count:
            print(start * 512, count * 512)
EOF
}
mount_part() {      # <file> <offset> <size> <dir>
    local l rc
    l=$(losetup -f --show -r -o "$2" --sizelimit "$3" "$1") || return 1
    mount -t ext4 -o ro,noload "$l" "$4" 2>/dev/null
    rc=$?
    losetup -d "$l" 2>/dev/null     # while mounted: the kernel frees it with the mount
    return $rc
}

# <root> -> the folder in it that holds the game's folder, if it has one
home_of() {
    local h p
    for h in home/debian opt; do
        for p in emumm pin; do
            [ -f "$1/$h/$p/$p" ] && { echo "$h"; return 0; }
        done
    done
    return 1
}

# The outer partition with emmc.img (installer / card), or the game's own
# root if this image IS the eMMC.
GAME=
GHOME=
while read -r off size; do
    mount_part "$IMG" "$off" "$size" "$M/outer" || continue
    EMMC=
    for e in emmc.img opt/pinstall/emmc.img; do
        [ -f "$M/outer/$e" ] && { EMMC=$M/outer/$e; break; }
    done
    if [ -n "$EMMC" ]; then
        while read -r o2 s2; do
            mount_part "$EMMC" "$o2" "$s2" "$M/game" || continue
            GHOME=$(home_of "$M/game") && { GAME=$M/game; break; }
            umount "$M/game"
        done < <(parts "$EMMC")
    elif GHOME=$(home_of "$M/outer"); then
        GAME=$M/outer
    fi
    [ -n "$GAME" ] && break
    cleanup; mkdir -p "$M/outer" "$M/game"
done < <(parts "$IMG")
[ -n "$GAME" ] || { echo "prepare.sh: $IMG holds no Chicago Gaming game (no emmc.img, and no emumm or pin folder in /home/debian or /opt)" >&2; exit 4; }

PROG=
for p in emumm pin; do
    [ -f "$GAME/$GHOME/$p/$p" ] && { PROG=$p; break; }
done
[ -n "$PROG" ] || { echo "prepare.sh: no emumm or pin program on the card" >&2; exit 4; }
TITLE=$(python3 "$CGC_TOOLS/cgctitles.py" detect "$GAME/$GHOME/$PROG") ||
    { echo "prepare.sh: a CGC card, but not a title this rig knows" >&2; exit 4; }

# A multi-boot card's other versions (PAD-2514), next to the game's folder
ALL=("$GAME/$GHOME/$PROG")
[ -f "$GAME/$GHOME/pad_boot/start.sh" ] && ALL+=("$GAME/$GHOME/pad_boot")
need=$(( $(du -skc "${ALL[@]}" | tail -1 | cut -f1) + 64 * 1024 ))
mkdir -p "$CGC_CACHE"
free=$(df -Pk "$CGC_CACHE" | awk 'NR==2 {print $4}')
if [ "$free" -lt "$need" ]; then
    echo "prepare.sh: need about $((need / 1024)) MB free in $CGC_CACHE, have $((free / 1024)) MB" >&2
    exit 3
fi

rm -rf "$DEST.tmp"
mkdir -p "$DEST.tmp/sysroot"
echo "progress 5"
# in one go: files the versions share stay one file
cp -a "${ALL[@]}" "$DEST.tmp/" ||
    { rm -rf "$DEST.tmp"; echo "prepare.sh: copying the game folder failed" >&2; exit 5; }
# A stripped program (Cactus Canyon 1.1.7) gets the names the shim hooks by
if [ "$PROG" = pin ]; then
    python3 "$CGC_TOOLS/cgcsyms.py" "$DEST.tmp/$PROG/$PROG" ||
        { rm -rf "$DEST.tmp"; echo "prepare.sh: this build of Cactus Canyon is not one the rig knows" >&2; exit 4; }
fi
echo "progress 80"
# The libraries: the program's DT_NEEDED, and theirs, from the card's own
# system - plus libdl (build.sh links the shim against it) and libgcc_s, which
# the C library only loads when a thread ends (Cactus Canyon 1.1.7).
python3 - "$GAME" "$DEST.tmp/$PROG/$PROG" "$DEST.tmp/sysroot" <<'EOF' ||
import os, shutil, struct, sys
root, prog, out = sys.argv[1:4]
DIRS = ["lib/arm-linux-gnueabihf", "usr/lib/arm-linux-gnueabihf", "lib", "usr/lib"]


def needed(path):
    with open(path, "rb") as f:
        d = f.read()
    if d[:4] != b"\x7fELF" or d[4] != 1:
        return []
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    out = []
    for s in secs:
        if s[1] != 6:                      # SHT_DYNAMIC
            continue
        strtab = secs[s[6]]
        for off in range(s[4], s[4] + s[5], 8):
            tag, val = struct.unpack_from("<iI", d, off)
            if tag == 0:
                break
            if tag == 1:                   # DT_NEEDED
                a = strtab[4] + val
                out.append(d[a:d.index(b"\0", a)].decode())
    return out


todo = needed(prog) + ["ld-linux-armhf.so.3", "libdl.so.2", "libpthread.so.0", "libc.so.6",
                      "libgcc_s.so.1"]
seen = set()
while todo:
    n = todo.pop()
    if n in seen:
        continue
    seen.add(n)
    for d in DIRS:
        src = os.path.join(root, d, n)
        if os.path.exists(src):
            dst = os.path.join(out, d, n)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.realpath(src), dst)
            todo += needed(dst)
            break
    else:
        # not where Debian keeps it (AFM's libSDL_mixer): anywhere on the card
        hit = None
        for d in ("usr/local/lib", "home", "opt", "usr", "lib"):
            for dp, _dn, fn in os.walk(os.path.join(root, d)):
                if n in fn:
                    hit = os.path.join(dp, n)
                    break
            if hit:
                break
        if hit:
            dst = os.path.join(out, "usr/lib/arm-linux-gnueabihf", n)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.realpath(hit), dst)
            todo += needed(dst)
        else:
            print("prepare.sh: %s not on the card" % n, file=sys.stderr)
print("libraries: %d" % len(seen))
EOF
    { rm -rf "$DEST.tmp"; echo "prepare.sh: collecting the libraries failed" >&2; exit 5; }
# /lib/ld-linux-armhf.so.3 is where the program asks for its loader
[ -f "$DEST.tmp/sysroot/lib/ld-linux-armhf.so.3" ] ||
    cp "$DEST.tmp/sysroot/lib/arm-linux-gnueabihf/ld-linux-armhf.so.3" "$DEST.tmp/sysroot/lib/" 2>/dev/null ||
    { rm -rf "$DEST.tmp"; echo "prepare.sh: no loader on the card" >&2; exit 5; }

ROM=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import cgctitles; print(cgctitles.find_rom(sys.argv[2]) or "")' \
    "$CGC_TOOLS" "$DEST.tmp/$PROG")
[ -n "$ROM" ] && python3 "$CGC_TOOLS/cgcroms.py" "$ROM" --json > "$DEST.tmp/names.json" ||
    { rm -rf "$DEST.tmp"; echo "prepare.sh: no switch table in the ROM or program ($ROM)" >&2; exit 5; }
python3 "$CGC_TOOLS/cgctitles.py" balls "$TITLE" "$DEST.tmp/names.json" > "$DEST.tmp/.pad_balls"
echo "$TITLE" > "$DEST.tmp/.pad_title"
echo "$PROG" > "$DEST.tmp/.pad_program"
echo "$IMG" > "$DEST.tmp/.pad_source"
chmod -R a+rX "$DEST.tmp"
touch "$DEST.tmp/.complete"
rm -rf "$DEST"
mv "$DEST.tmp" "$DEST" || exit 5
echo "progress 100"
echo "build=$DEST"
