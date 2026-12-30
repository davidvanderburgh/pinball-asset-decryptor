#!/bin/bash
# proof_pad2747.sh <key>[:args] ... - proof_pad2747.py for each title at the same time, as root in PAD-Runtime (from Git
# Bash). "tank:--only=udder,zulu" gives a title its own arguments. BoF's keys go over in the environment only.
cd "$(dirname "$0")/.." || exit 2
W=/mnt/c${PWD#/c}
export MSYS_NO_PATHCONV=1
case " $* " in *bof_*) export BOF_KEYS="$(python -c 'from pinball_decryptor.webui.emulate_bof_core import title_keys; print(title_keys())')"
                       export WSLENV=BOF_KEYS ;; esac
mkdir -p /c/tmp/PAD-2747/rig
for t in "$@"; do
    k=${t%%:*}; args=; [ "$k" != "$t" ] && args=${t#*:}
    wsl -d PAD-Runtime -u root --cd / env HOME=/home/david python3 "$W/scripts/proof_pad2747.py" "$k" ${args//,,/ } \
        > "/c/tmp/PAD-2747/rig/$k.out" 2>&1 < /dev/null &
done
wait
