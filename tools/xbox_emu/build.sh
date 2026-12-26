#!/bin/bash
# build.sh - criufix.so, the fix criu needs on newer kernels (criufix.c).
cd "$(dirname "$0")" && gcc -O2 -shared -fPIC -Wall -o criufix.so criufix.c -ldl
