#!/usr/bin/env python3
"""Lay the machine down AT REST in the shared block.

    seed_rest.py [DUMP] [--title TITLE]            before the game boots
    seed_rest.py [DUMP] [--title TITLE] --settle   once the game's own tables are read
    seed_rest.py [DUMP] --settle --was OLDER       they were read again, and may have changed

Why this runs before the game and not just in the UI: the game latches its ball
count at power-up from what the trough reads on the very first frames.  The
trough switches are inverted optos - a present ball reads OPEN - so a shim idle
frame (matrix electrically open) looks to the game like a JAMMED, PHANTOM-BALL
mess, and a UI that only seats the trough AFTER the game is up is already too
late: the game has decided balls are missing and never recovers.  So we lay
down the correct rest state - trough full, other inverted optos clear, door
shut - into the block first, using the cached device dump for the inverted set.

WHOSE MAP (PAD-2518): the rig slot has ONE dump, and it holds whichever title
ran last.  Godfather seeded from Guns N' Roses' map started with fourteen beams
reading "ball there"; the first shot over each changed nothing and was missed.
So the map is chosen by title: the slot's dump when it is this title's, else
the copy jjpsw_launch.sh saved the last time this title ran, else the slot's
dump all the same - with no seed at all the trough reads jammed - and --settle
puts the frame right once the game is up and its own tables are read.

A game can still change its map after the first good read: Guns N' Roses LE first
has the Coma lockup's inverted opto on an input that ends up as a plain unused
switch.  --was clears just the inputs whose polarity changed between the two
reads, and touches nothing else: a ball may be in play by then.

If there is no dump at all (a brand-new title, first ever boot), we leave the
shim idle frame alone; the dump that run writes settles it.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jjpslot                                                   # noqa: E402
import jjpsw                                                     # noqa: E402
import jjpball                                                   # noqa: E402


def dump_is_title(devices, title):
    """Was this dump read out of TITLE's game?  swdump records the ELF's path."""
    return bool(title) and '/%s/' % title in (devices.get('elf') or '')


def _load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def choose_dump(dev_path, title):
    """(devices, note): the map to seed TITLE from, and what to say about it."""
    mine = _load(dev_path)
    if mine is not None and (not title or dump_is_title(mine, title)):
        return mine, ''
    if title:
        saved = _load(jjpslot.saved_devices_json(title))
        if saved is not None and dump_is_title(saved, title):
            return saved, "%s's saved switch map" % title
    if mine is None:
        return None, ''
    return mine, ("another title's switch map (none saved for %s yet) - some switches "
                  "start wrong and are put right once the game is up" % title)


def read_switches(devices):
    """({(byte, mask): switch}, the inverted optos among them)."""
    switches = {}
    for s in devices.get('switches') or []:
        fb, mask = s.get('frame_byte'), s.get('frame_bit')
        if fb is None or not mask or fb >= jjpsw.FRAME_LEN:
            continue
        switches.setdefault((fb, mask), s)
    inverted = {k for k, s in switches.items()
                if s.get('inverted') and not jjpsw.direct_byte(k[0])}
    return switches, inverted


class _Frame(jjpsw.SwitchShm):
    """A private block to work a frame out in: SwitchShm's polarity rules, no game reading it."""

    def __init__(self, inverted):
        self.map = bytearray(jjpsw.SHM_SIZE)
        self.inverted = inverted

    def frame(self):
        return bytes(self.map[jjpsw.OFF_IN_FRAME:jjpsw.OFF_IN_FRAME + jjpsw.FRAME_LEN])


def rest_frame(switches, inverted):
    """(the 64 bytes of this title at rest, its trough positions, how they were found)."""
    f = _Frame(inverted)
    f.idle()                                     # inverted optos -> clear
    for k, s in switches.items():
        if (s.get('symbol') or '').lower() == 'dswitch_coin_door_open':
            f.set_switch(k[0], k[1], True)       # coin door shut
            break
    positions, how = jjpball.find_trough(switches)
    for _n, k in positions:
        f.set_switch(k[0], k[1], True)           # a ball at every position
    return f.frame(), positions, how


def lay(shm, frame):
    """Write only the bytes that differ; returns how many did.

    NOT shm.idle() and then the trough: the game reads the frame thousands of
    times a second, so it would see the trough empty and fill again.
    """
    n = 0
    for i, b in enumerate(frame):
        if shm.map[jjpsw.OFF_IN_FRAME + i] != b:
            shm.map[jjpsw.OFF_IN_FRAME + i] = b
            n += 1
    return n


def active_names(shm, switches):
    """The switches off the trough that read closed / ball there, by symbol."""
    trough = {k for _n, k in jjpball.find_trough(switches)[0]}
    return sorted(s.get('symbol') or '?' for k, s in switches.items()
                  if k not in trough and not jjpsw.direct_byte(k[0])
                  and shm.get_switch(*k))


def settle_changed(shm, was, now):
    """Clear the inputs that are inverted in one map and not in the other; returns their names."""
    old = read_switches(was)[1]
    switches, shm.inverted = read_switches(now)
    trough = {k for _n, k in jjpball.find_trough(switches)[0]}
    names = []
    for k in sorted((old ^ shm.inverted) - trough):
        if shm.get_switch(*k):
            shm.set_switch(k[0], k[1], False)
            names.append((switches.get(k) or {}).get('symbol') or '%d.%#04x' % k)
    return names


def main(argv=None):
    ap = argparse.ArgumentParser(description='Lay the machine down at rest.')
    ap.add_argument('dump', nargs='?', default=None)
    ap.add_argument('--title', default='')
    ap.add_argument('--settle', action='store_true',
                    help="the game is up: correct the frame from the map just read")
    ap.add_argument('--was', default='',
                    help='with --settle: the map read before this one; clear only what changed')
    a = ap.parse_args(argv)
    devices, note = choose_dump(a.dump or jjpslot.devices_json(), a.title)
    if devices is None:
        print('seed_rest: no device dump yet - leaving the shim idle frame')
        return 0
    if a.settle and a.title and not dump_is_title(devices, a.title):
        print("seed_rest: this title's own switch map was not read - frame left as it is")
        return 1
    switches, inverted = read_switches(devices)
    if not inverted and not any(s.get('inverted') for s in devices.get('switches') or []):
        print('seed_rest: dump predates the inverted flag - re-run swdump; '
              'leaving idle frame')
        return 0
    frame, positions, how = rest_frame(switches, inverted)
    if a.settle and not positions:
        print('seed_rest: no trough in the switch map yet - frame left as it is')
        return 1

    shm = jjpsw.SwitchShm()
    shm.inverted = inverted
    if a.settle and a.was:
        was = _load(a.was)
        names = settle_changed(shm, was, devices) if was else []
        print("seed_rest: the game's map was read again - %s"
              % ('cleared ' + ', '.join(names) if names else 'nothing to clear'))
        return 0
    if a.settle:
        wrong = active_names(shm, switches)
        n = lay(shm, frame)
        print('seed_rest: settled on the game\'s own map - %s'
              % ('%d switch(es) were wrongly held: %s' % (len(wrong), ', '.join(wrong))
                 if wrong else '%d byte(s) corrected' % n if n else 'nothing to correct'))
        return 0
    lay(shm, frame)
    if note:
        print('seed_rest: using ' + note)
    print('seed_rest: rest state laid down - trough %d/%d (%s), door shut, '
          '%d inverted optos' % (len(positions), len(positions), how, len(inverted)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
