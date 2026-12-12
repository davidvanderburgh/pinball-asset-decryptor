#!/usr/bin/env python3
"""jjprec.py - record a rig session's board frames to a file, and replay one.

  jjprec.py record  OUT.jjprec [--seconds N] [--devices jjp_devices.json]
  jjprec.py replay  IN.jjprec  [--speed 1.0] [--loop] [--force] [--shm NAME]
  jjprec.py dump    IN.jjprec  [--limit N]          (one JSON line per frame)

WHAT IS RECORDED
Every OUT frame the game writes to any board (IO coils, LED, ACC, TOP, TOP2,
each LilyPad and stepper unit), and every IN frame it reads that differs from
the last one that board served - switches, cabinet buttons, and whatever a
driver put in a mechanism board's IN row.  The drivers (jjpcuse.c and the
shim) push both into the block's recording ring while rec_on is set; this tool
sets it, drains the ring and clears it again.  A run that is not recording pays
nothing.

THE FILE
  line 1    b'JJPREC1 ' + JSON + b'\\n': the block version, board names, the
            device dump (switch / coil / lamp names with frame byte and bit -
            swdump.py's jjp_devices.json) and the block as it stood when the
            recording began (IN frames and every board's OUT row), so a replay
            starts from the same state
  then      72-byte records '<IBBBB64s': t_us (since the start), kind (0 OUT,
            1 IN, 255 = the trailer: JSON stats, lost frames), board, unit,
            length, data

REPLAY
Writes the frames back into a block through the same publish code the drivers
use (jjpblock.Block.out_publish), so the per-bit timing, unit rows and counters
read exactly as they did live, and puts the recorded IN frames where the game
would read them.  A table-side consumer can be built and tested against a
replay with no game running.  Replay refuses a block a live game is using
(game_pid alive) unless --force.
"""

import argparse
import jjpslot  # noqa: E402  this rig slot's own files (PAD-2071)
import json
import os
import random
import signal
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jjpblock as jb                                            # noqa: E402

MAGIC_LINE = b'JJPREC1 '
FILE_REC = struct.Struct('<IBBBB%ds' % jb.FRAME_LEN)
KIND_TRAILER = 255
DEFAULT_DEVICES = jjpslot.devices_json()


def snapshot(block):
    """The block's IN and OUT state, hex, for the file header."""
    return {
        'in_frame': block.in_frame().hex(),
        'out': [block.out_frame(b).hex() for b in range(jb.BOARD_COUNT)],
        'board_in': [block.in_serve(b, 0).hex() if b not in (jb.BOARD_IO, jb.BOARD_CAB)
                     else '' for b in range(jb.BOARD_COUNT)],
        'unit_in': [[block.in_serve(b, u).hex() for u in range(jb.UNIT_MAX)]
                    for b in (jb.BOARD_LILY, jb.BOARD_STEP)],
    }


def write_header(f, block, devices):
    hdr = {
        'format': 1,
        'block_version': jb.VERSION,
        'frame_len': jb.FRAME_LEN,
        'boards': {str(i): n for i, n in jb.BOARD_NAMES.items()},
        'kinds': {'0': 'out', '1': 'in', str(KIND_TRAILER): 'trailer'},
        'devices': devices,
        'start': snapshot(block),
        'recorded': time.strftime('%Y-%m-%dT%H:%M:%S'),
    }
    f.write(MAGIC_LINE + json.dumps(hdr, separators=(',', ':')).encode() + b'\n')


def read_file(path):
    """(header dict, [(t_us, kind, board, unit, data)], trailer dict)."""
    with open(path, 'rb') as f:
        line = f.readline()
        if not line.startswith(MAGIC_LINE):
            raise ValueError('%s: not a jjprec file' % path)
        hdr = json.loads(line[len(MAGIC_LINE):])
        body = f.read()
    recs, trailer = [], {}
    for o in range(0, len(body) - FILE_REC.size + 1, FILE_REC.size):
        t, kind, board, unit, n, data = FILE_REC.unpack_from(body, o)
        if kind == KIND_TRAILER:
            trailer = json.loads(data[:n] or b'{}')
            continue
        recs.append((t, kind, board, unit, data[:n]))
    return hdr, recs, trailer


def load_devices(path):
    if path and os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    return None


def record(block, out_path, seconds=None, devices=None, poll=0.005, stop=None):
    """Record until SECONDS pass, STOP() is true or SIGINT.  Returns stats."""
    if block.u32(jb.OFF_REC_ON):
        raise RuntimeError('another recording is running (rec_on set); '
                           'stop it first')
    session = random.randint(1, jb.M32)
    nxt = block.u32(jb.OFF_REC_HEAD)
    stats = {'frames': 0, 'out': 0, 'in': 0, 'lost': 0}
    t0 = jb.now_us()
    halt = [False]
    old = None
    if stop is None:
        def _sig(*_):
            halt[0] = True
        try:
            old = signal.signal(signal.SIGINT, _sig)
        except ValueError:                      # not the main thread
            pass
    with open(out_path, 'wb') as f:
        write_header(f, block, devices)
        block.put_u32(jb.OFF_REC_ON, session)
        end = None if seconds is None else time.monotonic() + seconds
        try:
            while True:
                last = halt[0] or (stop and stop()) or \
                    (end is not None and time.monotonic() >= end)
                if last:
                    block.put_u32(jb.OFF_REC_ON, 0)
                    time.sleep(poll)            # let in-flight pushes land
                head = block.u32(jb.OFF_REC_HEAD)
                if ((head - nxt) & jb.M32) > jb.REC_SLOTS:
                    skip = ((head - nxt) & jb.M32) - jb.REC_SLOTS
                    stats['lost'] += skip
                    nxt = (nxt + skip) & jb.M32
                while nxt != head:
                    r = block.rec_read(nxt)
                    if r is None:
                        time.sleep(0.0005)      # a writer mid-push: once more
                        r = block.rec_read(nxt)
                    nxt = (nxt + 1) & jb.M32
                    if r is None:
                        stats['lost'] += 1
                        continue
                    t, kind, board, unit, data = r
                    f.write(FILE_REC.pack((t - t0) & jb.M32, kind, board, unit,
                                          len(data), data))
                    stats['frames'] += 1
                    stats['out' if kind == jb.REC_OUT else 'in'] += 1
                if last:
                    break
                time.sleep(poll)
        finally:
            if block.u32(jb.OFF_REC_ON) == session:
                block.put_u32(jb.OFF_REC_ON, 0)
            if old is not None:
                signal.signal(signal.SIGINT, old)
        tr = json.dumps(stats, separators=(',', ':')).encode()[:jb.FRAME_LEN]
        f.write(FILE_REC.pack(0, KIND_TRAILER, 0, 0, len(tr), tr))
    return stats


def game_alive(block):
    """A game owns the block: its pid is alive, or a board was written in
    the last second (a driver that does not know the pid)."""
    pid = block.u32(jb.OFF_GAME_PID)
    if pid and os.path.exists('/proc/%d' % pid):
        return True
    now = jb.now_us()
    return any(block.u32(jb.OFF_OUT_WRITE_US + b * 4) and
               ((now - block.u32(jb.OFF_OUT_WRITE_US + b * 4)) & jb.M32) < 1_000_000
               for b in range(jb.BOARD_COUNT))


def apply_in(block, board, unit, data):
    if board in (jb.BOARD_IO, jb.BOARD_CAB):
        block.set_in_frame(data)
    elif jb.unit_kind(board) >= 0:
        block.set_unit_in(jb.unit_kind(board), unit, data)
    elif 0 <= board < jb.BOARD_COUNT:
        block.set_board_in(board, data)


def apply_start(block, start):
    block.set_in_frame(bytes.fromhex(start['in_frame']))
    for b, h in enumerate(start.get('out', [])):
        if h and b < jb.BOARD_COUNT:
            o = jb.OFF_OUT + b * jb.FRAME_LEN
            block.buf[o:o + jb.FRAME_LEN] = bytes.fromhex(h)
    for b, h in enumerate(start.get('board_in', [])):
        if h and b < jb.BOARD_COUNT:
            block.set_board_in(b, bytes.fromhex(h))
    for kind, units in enumerate(start.get('unit_in', [])):
        for u, h in enumerate(units):
            block.set_unit_in(kind, u, bytes.fromhex(h))


def replay(block, path, speed=1.0, loop=False, force=False, stop=None,
           sleep=time.sleep):
    if game_alive(block) and not force:
        raise RuntimeError('a game is using this block (pid %d, or a board '
                           'written this last second); replay into another '
                           '(--shm) or pass --force' % block.u32(jb.OFF_GAME_PID))
    hdr, recs, _ = read_file(path)
    if hdr.get('frame_len') != jb.FRAME_LEN:
        raise ValueError('%s: frame length %s, this block uses %d'
                         % (path, hdr.get('frame_len'), jb.FRAME_LEN))
    if not block.magic_ok():
        block.init()
    played = 0
    while True:
        apply_start(block, hdr['start'])
        wall0 = time.monotonic()
        for t, kind, board, unit, data in recs:
            if stop and stop():
                return played
            if speed > 0:
                wait = wall0 + t / 1e6 / speed - time.monotonic()
                if wait > 0:
                    sleep(wait)
            if kind == jb.REC_OUT:
                block.out_publish(board, unit, data, jb.now_us())
            elif kind == jb.REC_IN:
                apply_in(block, board, unit, data)
            played += 1
        if not loop:
            return played


def dump(path, limit=None, out=None):
    out = out or sys.stdout
    hdr, recs, trailer = read_file(path)
    names = hdr.get('boards', {})
    for i, (t, kind, board, unit, data) in enumerate(recs):
        if limit is not None and i >= limit:
            break
        out.write(json.dumps({'t_ms': round(t / 1000.0, 3),
                              'dir': 'out' if kind == jb.REC_OUT else 'in',
                              'board': names.get(str(board), board),
                              'unit': unit, 'data': data.hex()}) + '\n')
    sys.stderr.write('%d frames, trailer %s\n' % (len(recs), trailer))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('record', help='record frames to a file')
    r.add_argument('out')
    r.add_argument('--seconds', type=float)
    r.add_argument('--devices', default=DEFAULT_DEVICES,
                   help='device dump to embed (default %(default)s)')
    r.add_argument('--shm', default=jb.DEFAULT_SHM)
    p = sub.add_parser('replay', help='replay a file into a block')
    p.add_argument('file')
    p.add_argument('--speed', type=float, default=1.0,
                   help='1 = real time, 2 = twice as fast, 0 = no waiting')
    p.add_argument('--loop', action='store_true')
    p.add_argument('--force', action='store_true')
    p.add_argument('--shm', default=jb.DEFAULT_SHM)
    d = sub.add_parser('dump', help='print a file as JSON lines')
    d.add_argument('file')
    d.add_argument('--limit', type=int)
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'record':
            block = jb.Block.open(a.shm)
            st = record(block, a.out, a.seconds, load_devices(a.devices))
            print('jjprec: %(frames)d frames (%(out)d out, %(in)d in), '
                  '%(lost)d lost' % st)
        elif a.cmd == 'replay':
            block = jb.Block.open(a.shm, create=True)
            n = replay(block, a.file, a.speed, a.loop, a.force)
            print('jjprec: replayed %d frames' % n)
        else:
            dump(a.file, a.limit)
    except (RuntimeError, ValueError, OSError) as e:
        print('jjprec: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
