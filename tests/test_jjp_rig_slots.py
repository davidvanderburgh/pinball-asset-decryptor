"""JJP rig slots (PAD-2071): two different titles at once.

Rig 0 is the rig as it always was (jjp-0.lock, /var/tmp/jjp_run, display :1).
Rigs 1 and up are slots: `jjplock.sh take --any` hands out a free one, and
PAD_SLOT=N points every rig script at its own jail, display, boards, switch
block and run record. One Sentinel key opens one title, so a take for a title
that runs on another rig is refused, naming who has it.

These run a scratch copy of the rig against a scratch board (the harness of
test_jjp_riglock), so they touch nothing real.
"""
import os
import re

from tests.test_jjp_riglock import RIG, _RIG, _sh, pytestmark  # noqa: F401


def test_take_any_hands_out_free_slots_and_keeps_the_base_rig_apart():
    rc, out, err = _sh(_RIG + r'''
L take PAD-1 base run
L take --any PAD-2 godfather
L take --any PAD-3 wonka
L take --any PAD-2 again
L take --any PAD-4 more 2>&1 >/dev/null | grep -q "every JJP rig slot (1 to 2) is in use" && echo "full"
ls "$PAD_BOARD" | grep -c '^jjp-[0-9].lock$'
sed -n 's/.*"slot":\([0-9]*\).*/\1/p' "$PAD_BOARD/jjp-2.lock"
rm -rf "$t"
''')
    assert out.splitlines() == ["rig=jjp", "slot=1", "slot=2", "slot=1",
                                "full", "3", "2"], (out, err)


def test_pad_slot_points_use_and_release_at_that_slot():
    rc, out, err = _sh(_RIG + r'''
L take --slot 2 PAD-2 run
PAD_SLOT=2 L use PAD-2 drive && echo "mine"
PAD_SLOT=2 L use PAD-3 drive 2>/dev/null || echo "other refused"
L use PAD-3 drive && echo "base is free"
PAD_SLOT=2 L release PAD-2
[ -f "$PAD_BOARD/jjp-2.lock" ] || echo "gone"
rm -rf "$t"
''')
    assert out.splitlines() == ["slot=2", "mine", "other refused", "base is free",
                                "released JJP rig 2", "gone"], (out, err)


def test_a_title_another_rig_has_is_refused_naming_who():
    rc, out, err = _sh(_RIG + r'''
L take --any --title Godfather PAD-2 run
L take --any --title godfather PAD-3 run 2>&1 >/dev/null | grep -q "the godfather key is in use on JJP rig 1 by PAD-2. One key runs one title at a time" && echo "same title refused"
L take --any --title Wonka PAD-3 run
PAD_SLOT=2 L title PAD-3 Wonka && echo "own title ok"
L title PAD-4 GODFATHER 2>/dev/null || echo "title check refused"
rm -rf "$t"
''')
    assert out.splitlines() == ["slot=1", "same title refused", "slot=2",
                                "own title ok", "title check refused"], (out, err)


def test_a_running_title_with_no_lock_is_refused_too():
    rc, out, err = _sh(_RIG + r'''
run_record PAD-9
L take --any --title Wonka PAD-2 run 2>&1 >/dev/null | grep -q "the Wonka key is in use on the JJP rig by PAD-9" && echo "refused"
L take --any --title Godfather PAD-2 run
rm -rf "$t"
''')
    assert out.splitlines() == ["refused", "slot=1"], (out, err)


def test_list_shows_the_base_rig_and_only_busy_slots():
    rc, out, err = _sh(_RIG + r'''
L list | wc -l
L take --slot 2 PAD-2 run >/dev/null
L list
rm -rf "$t"
''')
    lines = out.splitlines()
    assert lines[0].strip() == "2", out
    assert lines[2].startswith("jjp ") and lines[3].startswith("jjp-2 ") and len(lines) == 4, out
    assert "PAD-2" in lines[3]


def test_a_slot_gets_its_own_jail_display_boards_and_switch_block():
    rc, out, err = _sh(r'''
for s in "" 2; do
  ( unset JJP_JAIL JJP_NESTED JJP_SHM_NAME JJP_DEV_PREFIX JJP_LOG_DIR JJP_DISPLAY
    PAD_SLOT=$s JJP_ISO= . "$R/padpath.sh" >/dev/null 2>&1
    echo "$JJP_SLOT|$JJP_JAIL|${JJP_NESTED:-:1}|${JJP_SHM_NAME:-/jjp_switches}|$JJP_DEV_PREFIX|$JJP_LOG_DIR" )
done
''')
    assert out.splitlines() == [
        "0|/var/tmp/jjp_run|:1|/jjp_switches||/var/tmp",
        "2|/var/tmp/jjp_slot2/run|:121|/jjp_switches_2|pad2|/var/tmp/jjp_slot2",
    ], (out, err)


def _src(name):
    with open(os.path.join(RIG, name), encoding="utf-8") as fh:
        return fh.read()


def test_shared_licence_daemons_are_never_restarted_under_another_slot():
    dongle = _src("dongle.sh")
    keep = dongle.index('[ -n "$(jjp_other_games)" ]')
    assert keep < dongle.index("pkill -9 -x aksusbd_x86_64"), "check before the restart"
    assert "for k in $KEYS" in dongle, "every attached key is registered"
    kill = _src("killgame.sh")
    assert kill.index("jjp_other_games") < kill.index("pkill -9 -x hasplmd_x86_64")


def test_a_slot_stops_only_its_own_tools():
    for name in ("stop.sh", "audio.sh", "jjpsw_launch.sh"):
        src = _src(name)
        assert not re.search(r"(?<![\w])pkill[^\n]*jjp(sw|pf|vol|keys|sw_launch)", src), name


def test_watch_asks_for_the_title_before_it_boots():
    src = _src("watch.sh")
    ask = src.index('jjplock.sh" title "$(jjp_own_label)" "$(jjp_title)" || exit 75')
    assert src.index('bash "$HERE/mount.sh"') < ask < src.index('bash "$HERE/run_game.sh"')


def test_jail_binds_are_one_way_so_tearing_one_down_spares_the_host():
    # Shared binds let one jail's unmounts reach Ubuntu's own /dev/pts and
    # /dev/shm (every `wsl -e` then fails); with two slot jails up it hit.
    jail = _src("jail.sh")
    bind = jail.index('mount --bind "$m" "$JJP_JAIL$m"')
    assert 'mount --make-rslave "$JJP_JAIL$m"' in jail[bind:bind + 600]
    assert 'mount --make-rslave "$JJP_JAIL/mnt/wslg"' in jail
    assert 'mount --make-rslave "$JJP_JAIL/tmp/.X11-unix"' in jail
    assert 'mount --make-rslave "$JJP_JAIL$WSL"' in _src("jjpgpu.sh")
    unjail = _src("unjail.sh")
    assert unjail.index('mount --make-rslave "$JJP_JAIL"') < unjail.index("umount -l")
