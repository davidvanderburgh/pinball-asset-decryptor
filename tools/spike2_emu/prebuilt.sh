#!/bin/bash
# prebuilt.sh - SOURCED. The rigs' own programs, built once and shipped with the app (PAD-2706).
#
#   . "$RIG/prebuilt.sh"
#   if pad_prebuilt_ok "$RIG/prebuilt" shim; then
#       pad_prebuilt_put "$RIG/prebuilt" hwshim.so "$ROOT/lib/hwshim.so"
#   else
#       ...compile, as always...
#   fi
#
# The first Emulate on a PC used to compile the shim, the renderer and the boot menu before
# anything could start. They come with the app now, in a prebuilt/ folder beside each rig's
# sources. Shared by tools/spike2_emu, spike3_emu, jjp_emu, ap_emu and dp_emu.
#
# A PREBUILT IS ONLY EVER USED FOR THE SOURCES IT WAS BUILT FROM. prebuilt/SOURCES.sha256
# (written by that rig's build_prebuilt.sh) holds, for each group of files:
#
#   group <name> <guest|x86_64> <digest of its sources>
#   src   <name> <source, relative to the rig's folder>
#   bin   <name> <sha256> <file in prebuilt/>
#
# Edit a source and its group stops matching: the rig compiles it, as it always did, until
# build_prebuilt.sh is run again. So a prebuilt can be late, never wrong. PAD_NO_PREBUILT=1
# compiles whatever the folder holds (build_prebuilt.sh uses it).

#: The digest of <file>... under <dir>, CRs dropped so a Windows checkout reads the same.
#: Fails when one is missing.
pad_prebuilt_digest() {         # <dir> <file>...
    local d=$1 f
    shift
    for f in "$@"; do [ -f "$d/$f" ] || return 1; done
    (cd "$d" && cat -- "$@") | tr -d '\r' | sha256sum | cut -d' ' -f1
}

#: Can this machine use <group> of <prebuilt dir> as it is, with nothing compiled?
pad_prebuilt_ok() {             # <prebuilt dir> <group>
    local dir=$1 group=$2 sums=$1/SOURCES.sha256 arch want bins sum file srcs
    [ -z "${PAD_NO_PREBUILT:-}" ] || return 1
    [ -f "$sums" ] || return 1
    arch=$(awk -v g="$group" '$1 == "group" && $2 == g { print $3; exit }' "$sums")
    want=$(awk -v g="$group" '$1 == "group" && $2 == g { print $4; exit }' "$sums")
    [ -n "$want" ] || return 1
    # a guest file runs inside the card's own filesystem, whatever this machine is
    [ "$arch" = guest ] || [ "$arch" = "$(uname -m)" ] || return 1
    srcs=$(awk -v g="$group" '$1 == "src" && $2 == g { print $3 }' "$sums")
    # shellcheck disable=SC2086
    [ "$(pad_prebuilt_digest "$dir/.." $srcs)" = "$want" ] || return 1
    bins=$(awk -v g="$group" '$1 == "bin" && $2 == g { print $3, $4 }' "$sums")
    [ -n "$bins" ] || return 1
    while read -r sum file; do
        [ "$(sha256sum 2>/dev/null -- "$dir/$file" | cut -d' ' -f1)" = "$sum" ] || return 1
        [ "$arch" = guest ] || pad_prebuilt_runs "$dir/$file" || return 1
    done <<< "$bins"
}

#: Does this Linux have every library, and a new enough C library, for <binary>? An older
#: distro of the user's own does not, and compiles.
pad_prebuilt_runs() {           # <binary>
    local out
    command -v ldd >/dev/null 2>&1 || return 1
    # ldd wants the execute bit to say nothing about it; a bit lost on the way here is not a "no"
    out=$(ldd "$1" 2>&1) || return 1
    case $out in *"not found"*) return 1 ;; esac
}

#: Put one shipped file in place. By rename: a copy written over a file a process has mapped
#: would change it under that process.
pad_prebuilt_put() {            # <prebuilt dir> <file> <destination>
    cp -- "$1/$2" "$3.new" && chmod 755 "$3.new" && mv -f -- "$3.new" "$3"
}

#: One rig's build_prebuilt.sh writes its SOURCES.sha256 with these two lines a group.
pad_prebuilt_record() {         # <prebuilt dir> <group> <guest|x86_64> "<source>..." "<file>..."
    local dir=$1 group=$2 arch=$3 srcs=$4 bins=$5 f sum
    # shellcheck disable=SC2086
    sum=$(pad_prebuilt_digest "$dir/.." $srcs) || { echo "prebuilt: a source of $group is missing" >&2; return 1; }
    echo "group $group $arch $sum"
    for f in $srcs; do echo "src $group $f"; done
    for f in $bins; do
        sum=$(sha256sum < "$dir/$f") || return 1
        echo "bin $group ${sum%% *} $f"
    done
}
