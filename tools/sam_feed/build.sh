#!/bin/sh
# Builds pinball_decryptor/resources/sam_feed/*.bin (needs gcc-arm-linux-gnueabihf). Run after a change here.
set -e
cd "$(dirname "$0")"
out=${1:-../../pinball_decryptor/resources/sam_feed}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$out"
one() {
    arm-linux-gnueabihf-gcc -marm -march=armv4t -mfloat-abi=soft -mno-unaligned-access -Os -Wall -Werror -ffreestanding \
        -fno-builtin -fno-tree-loop-distribute-patterns -fPIE -fvisibility=hidden -fno-stack-protector \
        -fno-asynchronous-unwind-tables -fno-tree-scev-cprop -fno-exceptions -nostdlib -static $2 \
        -Wl,--build-id=none,--no-warn-rwx-segments,-T,sam_feed.ld -o "$tmp/f.elf" sam_feed.c
    arm-linux-gnueabihf-objcopy -O binary -j .text "$tmp/f.elf" "$out/$1"
    wc -c "$out/$1"
}
one sam_feed.bin
one sam_feed_port.bin -DPORT
# what the two were built from: tests/test_pad2756_sam_score_feed.py fails when this is stale
cat sam_feed.c sam_feed.ld | tr -d '\r' | sha256sum | cut -d' ' -f1 > "$out/source.sha256"
