#!/bin/bash
# setup.sh - build the Python 2.7 every American Pinball title runs on, in
# $AP_PY.  Idempotent: a finished env (its .ready stamp) is left alone.
#
# AP's .pkg carries the game and its procgame/ but no interpreter or native
# library: the machine's OS provided Python 2.7, pySDL2 + SDL2_mixer/ttf/
# image, PyYAML, numpy, PIL, pyOSC (the OSC switch input mode) and OpenCV
# 2.4 (cv2.VideoCapture plays the movies; conda-forge's py27 OpenCV is 4.2,
# so aprun.py stands the 2.4 `cv2.cv` names in).
# Ubuntu 24.04 has no Python 2, so this takes them from conda-forge's
# archived py27 builds (micromamba, no root needed beyond /var/tmp).
# Every package is pinned in locks/*.txt and the three environments are made
# side by side (condaenv.sh, PAD-2706).
# The P-ROC module is ours (py/pinproc.py), not pypinproc.
set -eu
. "$(dirname "$0")/appath.sh"
. "$(dirname "$0")/condaenv.sh"
ap_ready && { echo "setup.sh: $AP_PY ready"; exit 0; }
cenv_lock "$AP_ROOT" ap_ready

cenv_begin "$AP_ROOT" py27 "$AP_PY"
# apiav (the A/V controller of Hot Wheels on) is native: GStreamer with the
# MP4/H.264 decoders its videos need, and SDL2.  Its own env - the py27 one
# pins an old GStreamer for OpenCV.
cenv_begin "$AP_ROOT" av "$AP_AV"
# Galactic Tank Force's 2026 build is Python 3.14 (its bytecode's magic) and
# draws through apiav, so it needs only PyYAML and oscpy beside the stdlib.
cenv_begin "$AP_ROOT" py3 "$AP_PY3"
cenv_wait "$AP_ROOT"

"$AP_PY/bin/pip" install -q "pysdl2==0.9.11" "pyOSC==0.3.5b5294" &
P=$!
"$AP_PY3/bin/pip" install -q "oscpy==0.6.0"
wait $P
PYSDL2_DLL_PATH=$AP_PY/lib "$AP_PY/bin/python" -c \
    "import cv2, yaml, numpy, PIL.Image, OSC, serial, sdl2, sdl2.sdlmixer, sdl2.sdlttf, sdl2.sdlimage"
"$AP_PY3/bin/python3" -c "import yaml, oscpy"
touch "$AP_PY/.ready"
echo "setup.sh: $AP_PY ready"
