#!/usr/bin/env python3
"""fakebus.py - a fake Spike 2 node bus on a pty, for testing codeselect --input hw.

Creates a pty, prints the slave path on stdout (first line, flushed), and
answers the wire protocol the way the boards + netbridge do (read_nodebus.md):

  unaddressed  0a 00 -> 03 00        03 00 -> 00 05 00
               07 xx / 08 xx         -> nothing
               00 (bare poll)        -> the next node wanting service: 1, 8, 0, 1, 8, 0 ...
  addressed    [0x80|node][n+1][payload][ck][reply_len]; a bad checksum is
               logged as 'BAD CK' and NOT answered
               f0 / f1 / any reply_len 0 -> nothing
               fe  -> 11-byte identity 00 01 21 00 23 00 02 00 64 00 01 + ck + STATUS 0
               f9 / fc -> 16 zero bytes + ck + 0
               ff  -> 8 zero bytes + ck + 0
               11  -> 8 switch bytes (the at-rest words below; pressed buttons
                      named in the control file clear their bit: left = node 8
                      bit 25, right = node 8 bit 24, start = node 1 bit 11,
                      action = node 1 bit 2, the lockdown-bar button) + u16 0
                      + ck + STATUS 0

Every frame is logged ('TX' = what the client sent, 'RX' = the reply).

--home-start BIT is a Home Edition cabinet (PAD-2217): no node 1 board at all
(frames to node 1 are never answered and the bare poll never names it), and
START is node 8 bit BIT (39 on Jurassic Park Home, 35 on Star Wars Home),
released = 1 at rest like every other button.

  fakebus.py [--control FILE] [--log FILE] [--path-file FILE] [--idle SEC] [--max SEC]
             [--home-start BIT]
"""
import argparse
import os
import select
import sys
import time

# ---------------------------------------------------------------- at rest
#
# Both words are OBSERVED, not invented. They are what the node bus carries
# with nothing pressed, taken from the `[swprime] node=N cur[]=prev[]=...` and
# `[nbchg] ... node=N <word>` lines the rig logs on every run (~190 runs on
# this disk, several titles). What each BIT means is the switch lists' word,
# not ours - see tools/spike2_emu/dump/tables/*/switch_list.txt.
#
# node 8: 00 ff 1f fb 40 00 00 00 - the flippers live in byte 3, released = 1
#   (bit 25 = 0x02 left, bit 24 = 0x01 right, both set here). Other titles
#   idle at other words in bytes 0-2 (0f dd ff fb .., 00 bc 7f ff ..) because
#   their playfields differ; bytes 3-7 are the same everywhere in the logs.
#
# node 1: 04 59 7f 00 00 00 00 00 - INFERRED as the platform at-rest word, and
#   then confirmed three ways:
#     * it is the word 187 of 190 logged runs prime node 1 with, across
#       godzilla, dungeons_and_dragons, batman, avengers and stranger_things;
#     * its set bits are EXACTLY the union of the node-1 bits that appear in
#       all 31 cached switch lists - {2, 8, 11, 12, 14, 16..22} = the lockdown
#       button, ticket notch, start, tournament start, tilt pendulum, the six
#       coins and slam tilt. Every bit with a switch reads 1 (released = 1 for
#       a button); every bit with no switch reads 0. There is no node-1 switch
#       above bit 22, which is why bytes 3-7 are zero.
#     * the press variants in those same logs move only the expected bit:
#       04 51 7f .. = bit 11 clear = START held, 00 59 7f .. = bit 2 clear =
#       the ACTION button held, 04 59 7e .. = bit 16 clear = Left Coin.
#   The previous value here, ff x8, was a guess, and a wrong one in the byte
#   that matters most: byte 0 carries bit 2, the Action button, so a fake bus
#   that idles it at 0xff also idles bits 0,1,3-7 made - switches that do not
#   exist on any list.
REST8 = bytes([0x00, 0xff, 0x1f, 0xfb, 0x40, 0x00, 0x00, 0x00])
REST1 = bytes([0x04, 0x59, 0x7f, 0x00, 0x00, 0x00, 0x00, 0x00])
# a node with no switch word of its own: all-ones is this fake's own choice,
# not an observation - no test drives one, and 'nothing pressed' is the only
# property that matters
REST_OTHER = bytes([0xff] * 8)
IDENTITY = bytes([0x00, 0x01, 0x21, 0x00, 0x23, 0x00, 0x02, 0x00, 0x64, 0x00, 0x01])
POLL_CYCLE = [1, 8, 0]


def hexs(b):
    return " ".join("%02x" % x for x in b)


def ck(body):
    return (-sum(body)) & 0xff


class FakeBus:
    def __init__(self, args):
        self.args = args
        self.logf = open(args.log, "a") if args.log else None
        self.master, self.slave = os.openpty()
        self.slave_name = os.ttyname(self.slave)
        self.buf = bytearray()
        self.poll_i = 0
        self.t0 = time.monotonic()
        self.last_traffic = None

    def log(self, msg):
        line = "%8.3f %s" % (time.monotonic() - self.t0, msg)
        if self.logf:
            self.logf.write(line + "\n")
            self.logf.flush()
        else:
            print(line, flush=True)

    def pressed(self):
        try:
            with open(self.args.control) as f:
                return set(f.read().split())
        except OSError:
            return set()

    def switches(self, node):
        if node == 8:
            sw = bytearray(REST8)
            p = self.pressed()
            if "left" in p:
                sw[3] &= ~0x02
            if "right" in p:
                sw[3] &= ~0x01
            hb = self.args.home_start
            if hb is not None:
                sw[hb >> 3] |= 1 << (hb & 7)        # released
                if "start" in p:
                    sw[hb >> 3] &= ~(1 << (hb & 7))
            return bytes(sw)
        if node == 1:
            sw = bytearray(REST1)
            p = self.pressed()
            if "start" in p:
                sw[1] &= ~0x08          # bit 11
            if "action" in p:
                sw[0] &= ~0x04          # bit 2 = Action / LOCKDOWN BUTTON
            return bytes(sw)
        return REST_OTHER

    def reply_addressed(self, node, payload, reply_len):
        if reply_len == 0 or not payload:
            return None
        if node == 1 and self.args.home_start is not None:
            return None                         # a Home Edition has no node 1 board
        pl = reply_len - 2
        cmd = payload[0]
        if cmd == 0x11:
            body = self.switches(node) + b"\x00\x00"
        elif cmd == 0xfe:
            body = IDENTITY
        elif cmd in (0xf9, 0xfc):
            body = bytes(16)
        elif cmd == 0xff:
            body = bytes(8)
        else:
            body = bytes(pl)
        body = (body + bytes(pl))[:pl]
        return body + bytes([ck(body), 0x00])

    def reply_unaddressed(self, cmd, payload):
        if cmd == 0x00:
            cycle = [8, 0] if self.args.home_start is not None else POLL_CYCLE
            n = cycle[self.poll_i % len(cycle)]
            self.poll_i += 1
            return bytes([n])
        if cmd == 0x0a:
            return bytes([0x03, 0x00])
        if cmd == 0x03:
            return bytes([0x00, 0x05, 0x00])
        return None

    def send(self, data):
        if data:
            os.write(self.master, data)
            self.log("RX %s" % hexs(data))

    def parse(self):
        """consume complete frames from self.buf"""
        while self.buf:
            b0 = self.buf[0]
            if b0 & 0x80:
                if len(self.buf) < 2:
                    return
                L = self.buf[1]
                total = L + 3
                if len(self.buf) < total:
                    return
                frame = bytes(self.buf[:total])
                del self.buf[:total]
                node = b0 & 0x7f
                payload = frame[2:2 + L - 1]
                reply_len = frame[L + 2]
                if sum(frame[:L + 2]) & 0xff:
                    self.log("TX %s BAD CK" % hexs(frame))
                    continue
                self.log("TX %s (node %d cmd %02x reply_len %d)" %
                         (hexs(frame), node, payload[0] if payload else 0, reply_len))
                self.send(self.reply_addressed(node, payload, reply_len))
            else:
                if b0 == 0x00:
                    total = 1
                else:
                    if len(self.buf) < 2:
                        return
                    total = 2 + self.buf[1]
                if len(self.buf) < total:
                    return
                frame = bytes(self.buf[:total])
                del self.buf[:total]
                self.log("TX %s (unaddressed)" % hexs(frame))
                self.send(self.reply_unaddressed(b0, frame[2:]))

    def run(self):
        print(self.slave_name, flush=True)
        if self.args.path_file:
            with open(self.args.path_file, "w") as f:
                f.write(self.slave_name + "\n")
        self.log("fakebus on %s (control %s)" % (self.slave_name, self.args.control))
        start = time.monotonic()
        while True:
            now = time.monotonic()
            if self.args.max and now - start > self.args.max:
                self.log("max time reached, exiting")
                break
            if self.args.idle and self.last_traffic and now - self.last_traffic > self.args.idle:
                self.log("idle for %.1fs, exiting" % self.args.idle)
                break
            r, _, _ = select.select([self.master], [], [], 0.1)
            if not r:
                continue
            try:
                data = os.read(self.master, 4096)
            except OSError:
                self.log("slave closed, exiting")
                break
            if not data:
                break
            self.last_traffic = time.monotonic()
            self.buf += data
            self.parse()
        if self.logf:
            self.logf.close()


def main():
    ap = argparse.ArgumentParser(description="fake Spike 2 node bus on a pty")
    ap.add_argument("--control", default="fakebus.ctl",
                    help="file naming pressed buttons: left right start action")
    ap.add_argument("--log", default=None, help="frame log (default stdout)")
    ap.add_argument("--path-file", default=None, help="also write the slave path here")
    ap.add_argument("--idle", type=float, default=0, help="exit after SEC without traffic (0 = never)")
    ap.add_argument("--max", type=float, default=120, help="exit after SEC total (0 = never)")
    ap.add_argument("--home-start", type=int, default=None, metavar="BIT",
                    help="a Home Edition: no node 1, START at node 8 bit BIT (0-63)")
    args = ap.parse_args()
    FakeBus(args).run()


if __name__ == "__main__":
    main()
