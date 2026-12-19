"""PAD-1979: a card store that a WSL restart unmounted is mounted again by the rig, or said loudly.

Unmounted, ~/cardcache pointed at nothing and every card booted off D: through 9p; PAD-1975's four-rig sweep then
failed eight healthy builds (hangs at boot, crashes or no game at Start). storemount.sh runs here for real, with a
fake `mountpoint` (a marker file) and a fake mounter."""
import os
import re
import shutil
import subprocess
import sys

import pytest

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
HAS_BASH = shutil.which("bash") is not None


def _text(name):
    with open(os.path.join(RIG, name), encoding="utf-8") as fh:
        return fh.read()


DRIVER = r"""
T=$(mktemp -d); mkdir -p "$T/home" "$T/bin" "$T/store/cardcache"
printf '#!/bin/sh\n[ -e "%s/up" ]\n' "$T" > "$T/bin/mountpoint"; chmod +x "$T/bin/mountpoint"
export PATH="$T/bin:$PATH" PAD_HOME="$T/home" PAD_STORE_MNT="$T/store" PAD_STORE_LOCK="$T/lock"
unset PAD_CARD_CACHE_DIR PAD_STORE_AUTOMOUNT
ok_mounter="echo call >> $T/calls; touch $T/up; echo mounted"
bad_mounter="echo call >> $T/calls; echo 'wsl --mount --name cards failed'; exit 1"
case_() {   # <name> <link: yes|no> <up: yes|no> <mounter> [VAR=value]
    rm -f "$T/home/cardcache" "$T/up" "$T/calls"
    [ "$2" = yes ] && ln -s "$T/store/cardcache" "$T/home/cardcache"
    [ "$3" = yes ] && touch "$T/up"
    err=$(env ${5:+"$5"} PAD_STORE_MOUNTER="$4" bash -c '. "$1"; store_ensure' _ "$T/storemount.sh" 2>&1); rc=$?
    echo "CASE $1 rc=$rc calls=$(wc -l < "$T/calls" 2>/dev/null || echo 0) up=$([ -e "$T/up" ] && echo yes || echo no)"
    echo "$err" | sed 's/^/  | /'
}
cat > "$T/storemount.sh"
case_ nostore no no "$ok_mounter"
case_ remount yes no "$ok_mounter"
case_ fails yes no "$bad_mounter"
case_ already yes yes "$ok_mounter"
case_ automount_off yes no "$ok_mounter" PAD_STORE_AUTOMOUNT=0
case_ own_cache_dir yes no "$ok_mounter" PAD_CARD_CACHE_DIR=/somewhere
rm -rf "$T"
"""


def _run():
    script = DRIVER.replace("cat > \"$T/storemount.sh\"", "cat > \"$T/storemount.sh\" <<'PADEOF'\n"
                            + _text("storemount.sh") + "\nPADEOF")
    out = subprocess.run(["bash", "-s"], input=script.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=120).stdout.decode()
    cases, cur = {}, None
    for line in out.splitlines():
        if line.startswith("CASE "):
            name, *kv = line.split()[1:]
            cur = cases[name] = dict(x.split("=", 1) for x in kv)
            cur["say"] = ""
        elif cur is not None and line.startswith("  | "):
            cur["say"] += line[4:] + "\n"
    assert len(cases) == 6, out
    return cases


@pytest.mark.skipif(not HAS_BASH, reason="needs bash")
@pytest.mark.skipif(sys.platform == "darwin", reason="the card store is the rig's (WSL)")
def test_store_mounts_again_once_and_says_so_or_warns():
    c = _run()
    # a machine without a store (every user's): nothing happens, nothing is said
    assert c["nostore"] == {"rc": "0", "calls": "0", "up": "no", "say": "\n"}
    # David's store, unmounted by a WSL restart: mounted, once, and said
    assert (c["remount"]["rc"], c["remount"]["calls"], c["remount"]["up"]) == ("0", "1", "yes")
    assert "was not mounted" in c["remount"]["say"] and "WARNING" not in c["remount"]["say"]
    # the mount fails: the rig goes on off D:, but says plainly what that costs and why
    f = c["fails"]
    assert (f["rc"], f["calls"]) == ("1", "1")
    assert "wsl --mount --name cards failed" in f["say"] and "WARNING" in f["say"] and "several rigs" in f["say"]
    # mounted already: not touched
    assert (c["already"]["rc"], c["already"]["calls"]) == ("0", "0")
    # PAD_STORE_AUTOMOUNT=0: left alone, still warned
    a = c["automount_off"]
    assert (a["rc"], a["calls"]) == ("1", "0") and "WARNING" in a["say"]
    # a cache dir of the caller's own: the store is not asked about
    assert (c["own_cache_dir"]["rc"], c["own_cache_dir"]["calls"]) == ("0", "0")


def test_cardmount_and_rigbatch_ensure_the_store_before_they_pick_a_cache():
    cm = _text("cardmount.sh")
    ensure = cm.index('\nstore_ensure\n')
    assert cm.index('. "$SELF/storemount.sh"\n') < ensure              # sourced first (PAD-2207 put copylock.sh between)
    assert ensure < cm.index('if [ -n "${PAD_CARD_CACHE_DIR:-}" ]; then\n    CACHE=$PAD_CARD_CACHE_DIR')
    assert cm.index('. "$SELF/padpath.sh"') < ensure                   # PAD_HOME first: its cardcache link
    rb = _text("rigbatch.sh")
    assert rb.index('store_out=$(bash "$RIG/storemount.sh" 2>&1)') < rb.index("# ---- stage the cards") + 400
    assert rb.index('store_out=$(bash "$RIG/storemount.sh" 2>&1)') < rb.index('STAGE=cache\nfi')
    sm = _text("storemount.sh")
    assert "mount -NoFill" in sm and "flock -w 180 9" in sm
    assert "\r" not in sm                                               # bash in WSL reads it


def test_hwshim_gives_king_kongs_event_133_list_room_before_the_threads_start():
    # King Kong's main thread push_backs onto a vector its worker thread walks unlocked; a grow
    # mid-walk read the freed block (NULL) and crashed 5 of 15 rig starts. The shim reserves it
    # once, at the first pthread_create, matched on the handler's own code.
    hw = _text("hwshim.c")
    assert '{ "king_kong_le 1.01",  0x7c1e8, 0x8a497c }' in hw
    assert '{ "king_kong_pro 1.01", 0x7b94c, 0x89445c }' in hw
    fn = hw[hw.index("static void kong_list_presize(void)"):]
    fn = fn[:fn.index("\n}\n")]
    assert "h[22] != 0xe5d0303cu" in fn                                  # ldrb r3,[r0,#60] at handler+0x58
    assert 'getenv("PAD_KONG_LIST")' in fn and 'getenv("PAD_GAME")' in fn
    assert "strncmp" not in fn                                          # declared later in hwshim.c
    create = hw[hw.index("int shim_pthread_create(unsigned long *th, void *attr, void *(*fn)(void *), void *arg)\n{"):]
    head = create[:create.index("if (!real_pthread_create)")]
    assert "__sync_bool_compare_and_swap(&kong_once, 0, 1)) kong_list_presize();" in head


def test_the_game_step_puts_a_dollar_in_but_the_coin_button_stays_one_coin():
    # King Kong charges $1.00 a credit and the left chute takes a quarter: one coin a try left
    # 3/4 of a credit after three tries, and Start was refused unless an earlier run had left change.
    pl = _text("plunge.py")
    assert re.search(r"^GAME_COINS = (\d+)$", pl, re.M) and int(re.search(r"^GAME_COINS = (\d+)$", pl, re.M).group(1)) >= 4
    game = pl[pl.index('elif what == "game":'):]
    game = game[:game.index("do_start(m)")]
    assert "do_coin(m, GAME_COINS)" in game
    assert "def do_coin(m, n=1):" in pl                                 # Insert coin: one a press
    assert 'do_coin(m, int(sys.argv[2]) if len(sys.argv) > 2 else 1)' in pl
