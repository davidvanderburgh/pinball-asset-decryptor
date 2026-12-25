#!/bin/bash
# PAD-2367: rebuild the six prebuilt PadModes.dll (Ubuntu, as root).  Each title's Managed/ comes straight out of its
# update file (only that folder is unpacked).  The two native
# libraries come out the same for every title; they are installed from Beetlejuice's build.
#   build_pad2367_unity.sh <folder of Spooky update files> [title]   (put them on a quick disk)
set -u
UPD=$1
T=$(cd "$(dirname "$0")/../tools/spooky_emu" && pwd)
U=$T/modes/unity
M=/var/tmp/pad2367_managed
O=/var/tmp/pad2367_unity_out
one() {   # <prebuilt title> <update file> <framework>
    local d=$M/$1 f=$UPD/$2 gh man pass
    if [ ! -e "$d/.whole" ]; then      # a stopped unpack leaves a part of the folder: start it again
        rm -rf "$d"; mkdir -p "$d"
        if [ "$(head -c 2 "$f" | od -An -tx1 | tr -d ' ')" = 1f8b ]; then
            tar -xzf "$f" -C "$d" --wildcards '*main_Data/Managed/*'
        elif [ "$(dd if="$f" bs=1 skip=257 count=5 2>/dev/null)" = ustar ]; then
            tar -xf "$f" -C "$d" --wildcards '*main_Data/Managed/*'
        else
            gh=$(mktemp -d)
            if pass=$(python3 "$T/spktitles.py" passphrase "$2"); then
                printf '%s' "$pass" | gpg --homedir "$gh" --batch --quiet --pinentry-mode loopback --passphrase-fd 0 \
                    -d "$f" 2>/dev/null | tar -xz -C "$d" --wildcards '*main_Data/Managed/*'
            else
                gpg --homedir "$gh" --batch --quiet -d "$f" 2>/dev/null | tar -xz -C "$d" --wildcards '*main_Data/Managed/*'
            fi
            rm -rf "$gh"
        fi
        [ -n "$(find "$d" -path '*main_Data/Managed/mscorlib.dll')" ] && touch "$d/.whole"
    fi
    man=$(find "$d" -type d -path '*main_Data/Managed' 2>/dev/null | sort | tail -1)
    [ -n "$man" ] || { echo "FAILED $1: no Managed folder in $2"; return 1; }
    # each title is compiled against its own game: two folders with the same game code means one was unpacked wrong
    if [ "$(md5sum "$M"/*/main_Data/Managed/Assembly-CSharp.dll "$M"/*/*/main_Data/Managed/Assembly-CSharp.dll 2>/dev/null \
            | grep -c "^$(md5sum < "$man/Assembly-CSharp.dll" | cut -d' ' -f1)")" != 1 ]; then
        echo "FAILED $1: another title's folder in $M holds the same game code"; return 1
    fi
    rm -rf "$O/$1"
    if bash "$U/build.sh" "$man" "$O/$1" "$3" >"$O.$1.log" 2>&1 && [ -s "$O/$1/PadModes.dll" ]; then
        install -m 644 "$O/$1/PadModes.dll" "$U/prebuilt/$1/PadModes.dll"
        if [ "$1" = beetlejuice ]; then
            install -m 644 "$O/$1/padunity.so" "$O/$1/padunity_dllmap.so" "$U/prebuilt/"
        fi
        echo "built $1 from $man"
    else
        echo "FAILED $1:"; tail -5 "$O.$1.log"
    fi
}
mkdir -p "$O"
WANT=${2:-}      # one title, or all six
while read -r title file fw; do
    if [ -z "$WANT" ] || [ "$WANT" = "$title" ]; then one "$title" "$file" "$fw" </dev/null; fi
done <<'LIST'
scooby_doo v2025.12.01.09.scooby scooby
beetlejuice v2026.09.15.11.beetlejuice bj
halloween_78 code_H78.pkg pc
ultraman code_UM.pkg pc
texas_chainsaw tcm-1_00.pkg pc-tcm
evil_dead 2026.07.15.ed ed
LIST
