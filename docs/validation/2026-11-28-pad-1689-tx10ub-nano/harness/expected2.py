"""PAD-1689: what a Realtek chip whose firmware is in the v2 ("RTBTCore") layout should receive, from the files alone.

    python expected2.py <fw.bin> <config.bin or -> <project id> <key id> <out prefix> [eco]

Layout: "RTBTCore", 8 version bytes, u32 section count, then sections {u32 opcode, u32 len, body}; the file ends with
the same trailer as v1 (instructions walking back from the 4-byte extension signature; opcode 0 = project id).
Section bodies of opcode 1 (patch snippets), 2 (dummy header) and 3 (security header, only when the chip has a key id,
and then only the sub-sections carrying that key) hold {u16 count, u16 reserved} then sub-sections
{u8 eco, u8 prio, u8 key/cb, u8, u32 len, data}.  A chip takes the sub-sections whose eco is its ROM version + 1, in
ascending prio; the config file follows.  Writes <out>.bin and <out>.rom (the ROM version the fake must report).
Without [eco] it uses the only eco the file has (and refuses a file with several).
"""
import struct
import sys

fw = open(sys.argv[1], 'rb').read()
cfg = b'' if sys.argv[2] == '-' else open(sys.argv[2], 'rb').read()
project_want, key, out = int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
assert fw[:8] == b'RTBTCore', fw[:8]
assert fw[-4:] == bytes((0x51, 0x04, 0xfd, 0x77))
p, project = len(fw) - 4, None
while p >= 23:
    op, ln, data = fw[p - 1], fw[p - 2], fw[p - 3]
    p -= 3
    if op == 0xff:
        break
    if op == 0 and ln == 1:
        project = data
        break
    p -= ln
assert project == project_want, project
nsec, = struct.unpack_from('<I', fw, 16)
pos, subs = 20, []
for s in range(nsec):
    opcode, slen = struct.unpack_from('<II', fw, pos)
    body = fw[pos + 8:pos + 8 + slen]
    pos += 8 + slen
    if opcode not in (1, 2, 3):
        continue
    n, = struct.unpack_from('<H', body, 0)
    q = 4
    for i in range(n):
        eco, prio, kid, _, ln = struct.unpack_from('<BBBBI', body, q)
        subs.append((opcode, eco, prio, kid, body[q + 8:q + 8 + ln], s, i))
        q += 8 + ln
ecos = sorted({x[1] for x in subs})
eco = int(sys.argv[6]) if len(sys.argv) > 6 else (ecos[0] if len(ecos) == 1 else None)
assert eco is not None, ('several ecos', ecos)
take = [x for x in subs if x[1] == eco and x[0] in (1, 2, 3) and (x[0] != 3 or (key and x[3] == key))]
take.sort(key=lambda x: x[2])
for x in subs:
    print('  section %d sub %d: opcode %d eco %d prio %d key %d len %d%s' % (x[5], x[6], x[0], x[1], x[2], x[3],
          len(x[4]), '  <- taken' if x in take else ''))
patch = b''.join(x[4] for x in take)
open(out + '.bin', 'wb').write(patch + cfg)
open(out + '.rom', 'w').write('%d\n' % (eco - 1))
print('%s: project %d, %d sections, ecos %s, using eco %d (rom %d) key %d: patch %d + config %d = %d bytes'
      % (sys.argv[1].split('/')[-1], project, nsec, ecos, eco, eco - 1, key, len(patch), len(cfg),
         len(patch) + len(cfg)))
