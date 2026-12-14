#!/bin/sh
# Build padagent (PAD-2091): the machine's (ARM32, static: it needs nothing from the card's libraries) and, with
# "host", one for this PC so tests can drive it against a stand-in game.
set -e
cd "$(dirname "$0")"
OUT=${PAD_INSIDER_OUT:-.}
FLAGS="-std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter"
arm-linux-gnueabihf-gcc $FLAGS -marm -static -s -o "$OUT/padagent" padagent.c
# Spike 3 (Pokemon and later) runs 64-bit ARM: set PAD_S3CC to an aarch64 gcc (in PAD-Runtime:
# PAD_S3CC=$(bash tools/spike3_emu/xgcc.sh)) to build padagent64 as well
[ -n "${PAD_S3CC:-}" ] && "$PAD_S3CC" $FLAGS -static -s -o "$OUT/padagent64" padagent.c
[ "$1" = host ] && gcc $FLAGS -o "$OUT/padagent.host" padagent.c
ls -l "$OUT"/padagent*
