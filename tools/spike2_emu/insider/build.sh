#!/bin/sh
# Build padagent (PAD-2091): the machine's (ARM32, static: it needs nothing from the card's libraries) and, with
# "host", one for this PC so tests can drive it against a stand-in game.
set -e
cd "$(dirname "$0")"
OUT=${PAD_INSIDER_OUT:-.}
FLAGS="-std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter"
arm-linux-gnueabihf-gcc $FLAGS -marm -static -s -o "$OUT/padagent" padagent.c
[ "$1" = host ] && gcc $FLAGS -o "$OUT/padagent.host" padagent.c
ls -l "$OUT"/padagent*
