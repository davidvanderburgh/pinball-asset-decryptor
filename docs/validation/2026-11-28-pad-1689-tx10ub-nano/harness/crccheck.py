"""PAD-1685: compare a 32-bit ARM module's __versions CRCs (and undefined symbols) with a tree's Module.symvers.

    python crccheck.py <Module.symvers> <module.ko> [...]
"""
import struct
import sys


def sections(data):
    shoff, = struct.unpack_from('<I', data, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', data, 0x2e)
    hdrs = [struct.unpack_from('<IIIIIIIIII', data, shoff + i * shentsize) for i in range(shnum)]
    stro = hdrs[shstrndx][4]

    def name(off):
        return data[stro + off:data.index(b'\0', stro + off)].decode()
    return {name(h[0]): h for h in hdrs}


def versions(path):
    data = open(path, 'rb').read()
    sec = sections(data)
    h = sec['__versions']
    out = {}
    for i in range(0, h[5], 64):
        crc, = struct.unpack_from('<I', data, h[4] + i)
        nm = data[h[4] + i + 4:h[4] + i + 64].split(b'\0')[0].decode()
        out[nm] = crc
    vm = data[data.index(b'vermagic='):].split(b'\0')[0].decode()
    return out, vm


def main():
    tree = {}
    for line in open(sys.argv[1]):
        crc, sym = line.split('\t')[:2]
        tree[sym] = int(crc, 16)
    for ko in sys.argv[2:]:
        v, vm = versions(ko)
        bad = [s for s, c in v.items() if tree.get(s) != c]
        print('%s: %d CRCs, %d differ or missing %s | %s' % (ko, len(v), len(bad), bad[:8], vm))


main()
