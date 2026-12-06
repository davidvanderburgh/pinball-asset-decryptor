import struct, math, sys
from collections import Counter
PAGE = 0x1000
elf = open(sys.argv[1], "rb").read()
phoff = struct.unpack_from("<Q", elf, 0x20)[0]
phentsize, phnum = struct.unpack_from("<HH", elf, 0x36)
buckets = {}
total = high = 0
for i in range(phnum):
    o = phoff + i * phentsize
    if struct.unpack_from("<I", elf, o)[0] != 1:   # PT_LOAD
        continue
    p_offset, p_vaddr, _pa, p_filesz = struct.unpack_from("<QQQQ", elf, o + 8)
    done = 0
    while done < p_filesz:
        chunk = min(PAGE, p_filesz - done)
        page = elf[p_offset + done:p_offset + done + chunk]
        n = len(page)
        c = Counter(page)
        e = -sum((v / n) * math.log2(v / n) for v in c.values())
        b = int(e * 2) / 2.0   # half-bit buckets
        buckets[b] = buckets.get(b, 0) + 1
        total += 1
        if e >= 7.5:
            high += 1
        done += chunk
for b in sorted(buckets):
    print("entropy %4.1f : %5d pages  %s" % (b, buckets[b], "#" * min(60, buckets[b] // 20)))
print("total pages %d  high(>=7.5) %d = %.1f MB" % (total, high, high * 4096 / 1e6))
