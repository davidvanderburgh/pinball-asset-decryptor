"""PAD-1685: what a Realtek Bluetooth chip should receive from its driver, worked out from the firmware files alone.

    python expected.py <fw.bin> <config.bin or -> <lmp_subver hex> <out prefix>

Independent of btrtl.c: reads the epatch layout (header, chip ids, lengths, offsets, trailing instructions with the
project id), picks the newest chip id in the file, and writes <out>.bin (patch with the file's version in its last
4 bytes, then the config) and <out>.rom (the ROM version the fake chip must report: chip id - 1).
"""
import struct
import sys

PROJECT_LMP = {0: 0x8723, 1: 0x8723, 2: 0x8821, 3: 0x8761, 8: 0x8822, 9: 0x8723, 10: 0x8821, 13: 0x8822, 14: 0x8761}


def main():
    fw = open(sys.argv[1], 'rb').read()
    cfg = b'' if sys.argv[2] == '-' else open(sys.argv[2], 'rb').read()
    lmp = int(sys.argv[3], 16)
    out = sys.argv[4]
    assert fw[:8] == b'Realtech', fw[:8]
    assert fw[-4:] == bytes((0x51, 0x04, 0xfd, 0x77))
    version, n = struct.unpack_from('<IH', fw, 8)
    ids = struct.unpack_from('<%dH' % n, fw, 14)
    lens = struct.unpack_from('<%dH' % n, fw, 14 + 2 * n)
    offs = struct.unpack_from('<%dI' % n, fw, 14 + 4 * n)
    p = len(fw) - 4
    project = None
    while p >= 17:
        op, ln, data = fw[p - 1], fw[p - 2], fw[p - 3]
        p -= 3
        if op == 0xff:
            break
        if op == 0 and ln == 1:
            project = data
            break
        p -= ln
    assert PROJECT_LMP.get(project) == lmp, (project, hex(lmp))
    i = max(range(n), key=lambda k: ids[k])
    patch = fw[offs[i]:offs[i] + lens[i] - 4] + struct.pack('<I', version)
    open(out + '.bin', 'wb').write(patch + cfg)
    open(out + '.rom', 'w').write('%d\n' % (ids[i] - 1))
    print('%s: project %d, version %08x, chip ids %s, using %d (rom %d), patch %d + config %d = %d bytes'
          % (sys.argv[1].split('/')[-1], project, version, list(ids), ids[i], ids[i] - 1, len(patch), len(cfg),
             len(patch) + len(cfg)))


main()
