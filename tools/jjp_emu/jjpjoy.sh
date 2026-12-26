#!/bin/bash
# jjpjoy.sh - play the running Jersey Jack game with a controller (PAD-2528): jjpjoy.py on PAD_SLOT's rig, as root
# (the block and the playfield window are root's).
exec python3 -u "$(cd "$(dirname "$0")" && pwd)/jjpjoy.py"
