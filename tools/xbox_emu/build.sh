#!/bin/bash
# build.sh - criufix.so, the fix criu needs on newer kernels (criufix.c), and
# boxgodot.so, what a Godot game needs in a box (boxgodot.c).
cd "$(dirname "$0")" || exit 1
gcc -O2 -shared -fPIC -Wall -o criufix.so criufix.c -ldl &&
    gcc -O2 -shared -fPIC -Wall -std=gnu11 -fno-stack-protector -o boxgodot.so boxgodot.c -ldl && strip --strip-unneeded boxgodot.so
objdump -T boxgodot.so criufix.so | grep -oE 'GLIBC_2\.[0-9]+' | sort -uV | tr '\n' ' '
