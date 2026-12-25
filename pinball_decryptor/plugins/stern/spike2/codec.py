"""Analytic re-encode for the Spike 2 audio codec (mono + stereo, all scales).

The codec is a per-sample stream cipher whose mixer applies a linear, invertible
volume multiply ``G(S) = (QMUL * sxth(S)) >> 16``:

    MONO:    out[g] = G(ROR16(body16[g], rb_g) ^ K_g)
    STEREO:  L = G(ROR16(u0, rbL) ^ KL)
             R = G(ROR16(u0, aR) ^ ROR16(u1, bR) ^ KR)   (R joint in u0, u1)

We recover the exact per-position keystream/rotates by driving the firmware codec
on probe bodies and reading the value the companding ``mul; asr #0x10`` feeds
(via a hook installed right at that ``mul``).  Then encoding is analytic and
bit-exact, with no per-scale port:

    MONO:    body16[g] = ROL16(invG(target) ^ K_g, rb_g)       (2 decodes/block)
    STEREO:  u0 = ROL16(invG(L) ^ KL, rbL)                     (3 decodes/block)
             u1 = ROL16(invG(R) ^ KR ^ ROR16(u0, aR), bR)
"""

import ctypes
import os
import struct

import numpy as np
from capstone import CS_ARCH_ARM, CS_MODE_ARM, Cs
from capstone.arm import ARM_OP_REG, ARM_SFT_ASR
from unicorn import UC_HOOK_CODE, UcError
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                               UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
                               UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10,
                               UC_ARM_REG_R11, UC_ARM_REG_R12, UC_ARM_REG_SP)

from .batch import BATCH, BATCH_MIN, BatchError, BlockBatch
from .emulator import BLOCK, VOL, _algn, band_params, bands_of

_md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
_md.detail = True

# the codec only ever reads its companding S out of one of these registers
_UCREG = {"r0": UC_ARM_REG_R0, "r1": UC_ARM_REG_R1, "r2": UC_ARM_REG_R2,
          "r3": UC_ARM_REG_R3, "r4": UC_ARM_REG_R4, "r5": UC_ARM_REG_R5,
          "r6": UC_ARM_REG_R6, "r7": UC_ARM_REG_R7, "r8": UC_ARM_REG_R8,
          "sb": UC_ARM_REG_R9, "sl": UC_ARM_REG_R10, "fp": UC_ARM_REG_R11,
          "ip": UC_ARM_REG_R12, "r9": UC_ARM_REG_R9, "r10": UC_ARM_REG_R10,
          "r11": UC_ARM_REG_R11, "r12": UC_ARM_REG_R12, "lr": UC_ARM_REG_LR,
          "r14": UC_ARM_REG_LR}


def _rorv(x, s):
    return ((x >> s) | (x << (16 - s))) & 0xffff


def _rolv(x, s):
    return ((x << s) | (x >> (16 - s))) & 0xffff


def _sxth_vec(x):
    x = x & 0xffff
    return np.where(x & 0x8000, x.astype(np.int64) - 0x10000, x).astype(np.int64)


#: every 16-bit word's highest set bit (0 for 0)
_TOP_BIT = np.array([max(0, w.bit_length() - 1) for w in range(1 << 16)],
                    dtype=np.int64)


def _onehot_rb(delta):
    """delta = ROR16(1, rb) (one-hot per element) -> rb = (16 - bitpos) & 15."""
    return (16 - _TOP_BIT[np.asarray(delta, np.int64) & 0xffff]) & 0xf


def _batched_captures(emu, p, sites, frames, jobs):
    """``{k: [what every site captured under each probe of *frames*]}`` for
    *jobs* ``[(k, cursor, seg, ...), ...]``, a batch of blocks to an emulator
    run (PAD-2451), or ``{}`` when anything at all was unexpected.  A block
    whose sites fired another number of times than the first block's is left
    out: it, like everything else missing here, is the ordinary recovery's."""
    out = {}
    drop_captures(emu)
    try:
        with BlockBatch(emu, p, emu.recover_entry(p), sites) as batch:
            i = 0
            while i < len(jobs):
                n = 1
                while (n < BATCH and i + n < len(jobs)
                       and jobs[i + n][1] == jobs[i][1] + 200 * n):
                    n += 1
                first, odd = divmod(jobs[i][1] - 200, 200)
                if odd or first < 0:
                    return {}
                probes = [batch.capture(first, n, f) for f in frames]
                for j in range(n):
                    out[jobs[i + j][0]] = [pr[j] for pr in probes]
                i += n
    except (BatchError, UcError):
        return {}
    fired = [len(c) for c in out[jobs[0][0]][0]]
    return {k: caps for k, caps in out.items()
            if all([len(c) for c in pr] == fired for pr in caps)}


def _invG(target, qmul):
    """Nearest 16-bit S whose G(S)=(qmul*sxth(S))>>16 is closest to target."""
    t = np.asarray(target, dtype=np.int64)
    v0 = np.round(t.astype(np.float64) * 65536.0 / qmul).astype(np.int64)
    best = None; besterr = None
    for dv in (-2, -1, 0, 1, 2):
        v = np.clip(v0 + dv, -32768, 32767)
        g = (qmul * v) >> 16
        err = np.abs(g - t)
        if best is None:
            best, besterr = v, err
        else:
            take = err < besterr
            best = np.where(take, v, best)
            besterr = np.where(take, err, besterr)
    return (best & 0xffff), besterr


def decode_word(word, r, x, qmul):
    """The sample a body word renders as in one keystream context:
    ``(qmul * sxth(ROR16(word, r) ^ x)) >> 16`` — the codec's decode with the
    per-sample rotate ``r`` and additive keystream (XOR mask) ``x`` folded to
    scalars.  For stereo u1 words fold the u0 coupling into ``x``
    (``x = KR ^ ROR16(u0, aR)``)."""
    s = (_rorv(int(word) & 0xffff, int(r) & 0xf) ^ (int(x) & 0xffff)) & 0xffff
    v = s - 0x10000 if s & 0x8000 else s
    return (int(qmul) * v) >> 16


# Frames at the very END of a slot left as stock bytes when we encode the
# lead-out (see ``_encode_leadout``).  A delta<0 sound reads its frame 0 from
# the word(s) BELOW its body_off -- which physically live in the layout
# PREDECESSOR's last frames.  So the tail of every slot may be the next
# sound's head, and rewriting it would clobber that head (the mirror of
# ``engine._resolve_shared_boundary``).  Observed deltas are -1 (Elvira HoH
# 1.13, 303/400 sampled) and -2 (LZ 1.11 idx5103); 8 frames is generous cover
# and still only 0.18 ms of stock audio versus the 4.5 ms we used to leave.
LEADOUT_MARGIN = 8


def experiment_covers(p):
    """True when the experimental encode modes apply to this sound.

    ``PAD_STERN_EXPERIMENT_IDXS`` (GUI: Advanced audio options, "only these
    idx numbers") narrows the head/tail experiment modes to a comma-separated
    idx list, so a single card can carry treated slots AND untouched controls
    for an A/B on the real machine.  Unset/empty = every sound."""
    raw = os.environ.get("PAD_STERN_EXPERIMENT_IDXS", "").strip()
    if not raw:
        return True
    try:
        wanted = {int(t) for t in raw.replace(";", ",").split(",") if t.strip()}
    except ValueError:
        return True
    return int(p.get("idx", -1)) in wanted


def extend_length(p, extra):
    """A copy of ``p`` whose header length is ``extra`` samples longer.

    Keystream recovery drives the firmware codec, and the codec stops at the
    sound's own length -- so recovery past the emitted range captures nothing
    at the true length (the v0.57.2 finding) but works fine once the header
    says the sound is longer.  The length lives at +0x10 of the raw object.
    Returns None when there's no raw object to patch."""
    q = dict(p, length=int(p["length"]) + int(extra))
    raw = p.get("_rawobj")
    if not raw:
        return None
    b = bytearray(raw)
    if len(b) < 0x14:
        return None
    struct.pack_into("<I", b, 0x10, q["length"])
    q["_rawobj"] = bytes(b)
    return q


def pick_shared_word(pred_ctx, self_ctx, tol=2):
    """The 16-bit value for storage TWO sounds both render — the head word of
    a delta<0 encode window, which physically lives in the layout-
    predecessor's slot, so hardware decodes it once per keystream (see
    ``engine._resolve_shared_boundary``).

    Contexts are ``(r, x, qmul, target)`` per :func:`decode_word`.  The two
    decode maps are bit-permuted XORs of each other, so a single word rarely
    satisfies both exactly; the sides are NOT symmetric though.  The
    predecessor's sample lands at the end of its faded-out tail, where any
    residual is a naked pop and nothing more can be done about it — so its
    error is minimized lexicographically first (within *tol* counts of its
    optimum, which enumeration makes essentially exact).  Our own sample 0
    can decode to whatever the remaining freedom allows, because the caller
    absorbs it by re-encoding the following samples as a short decay ramp.

    Returns ``(word, pred_err, self_val)`` — ``self_val`` is the SIGNED
    sample our side actually decodes (feed it to the ramp)."""
    W = np.arange(0x10000, dtype=np.int64)

    def dec(ctx):
        r, x, qmul, t = ctx
        S = _rorv(W, int(r) & 0xf) ^ (int(x) & 0xffff)
        return (int(qmul) * _sxth_vec(S)) >> 16, int(t)

    gp, tp = dec(pred_ctx)
    ep = np.abs(gp - tp)
    cand = np.flatnonzero(ep <= int(ep.min()) + int(tol))
    gs, ts = dec(self_ctx)
    w = int(cand[int(np.argmin(np.abs(gs[cand] - ts)))])
    return w, int(ep[w]), int(gs[w])


# Body-word offset probe (see GenRecover._calibrate / StereoRecover._calibrate).
# TWO markers, far enough apart that their hit indices can't be confused, and
# both inside the first captured block.
DELTA_Q1, DELTA_Q2 = 10, 37
# Physically plausible deltas: the body pointer is set at `base` (0) or a few
# words below it (observed -1 across most builds, -2 on LZ 1.11 idx5103).  A
# POSITIVE delta would mean a sample reading a body word ahead of itself, which
# no build does -- seeing one means the probe matched noise.
DELTA_MIN, DELTA_MAX = -4, 0


def _delta_from_hits(hits, q1=DELTA_Q1, q2=DELTA_Q2):
    """Body-word offset from the indices where a marker probe's sample differs
    from the zero probe by exactly 0xFFFF.

    The marker is rotate-invariant, so the sample it feeds satisfies
    ``S ^ K == 0xFFFF`` exactly -- but so does any sample where two *unrelated*
    keystream values happen to XOR to 0xFFFF (1/65536 per sample; across ~200
    samples per probe that is ~0.3% per sound, i.e. ~25 sounds on a big catalog
    like Deadpool's 8175).  Taking the FIRST hit therefore mis-calibrated the
    rare sound whose noise collision landed before the real marker -- e.g.
    Deadpool Pro 1.16 idx7146 hit at i=5 and derived delta=+5, shifting the
    whole encode window by five words so its re-encode decoded to noise.

    With markers at TWO positions the true delta produces hits at BOTH
    ``q1 - delta`` and ``q2 - delta`` -- a pair exactly ``q2 - q1`` apart -- so
    a lone collision is ignored.  Falls back to a single hit only when it is a
    physically plausible delta, and finally to 0 (the historical default)."""
    hs = {int(i) for i in hits}
    step = q2 - q1
    for i in sorted(hs):
        if i + step in hs:
            return q1 - i
    for i in sorted(hs):
        d = q1 - i
        if DELTA_MIN <= d <= DELTA_MAX:
            return d
    return 0


def _asr16_src_regs(ins):
    """Register operands this instruction arithmetic-shifts right by 16 -- the
    codec's ``>>16`` after the volume multiply.  Capstone tags the shifted
    operand the same way for BOTH the standalone ``asr rD, rS, #0x10`` (the rS
    operand carries ``asr #16``) and the folded ``add rD, rN, rM, asr #16`` (the
    rM operand carries it), so one rule covers both.  Older builds use the
    standalone form; some (e.g. Godzilla stereo) fold the shift into the
    consuming add, which the old standalone-only scan missed entirely."""
    return [ins.reg_name(o.reg) for o in ins.operands
            if o.type == ARM_OP_REG and o.shift.type == ARM_SFT_ASR
            and o.shift.value == 16]


def _find_companding_all(mu, fn_addr, n=0xC00):
    """All distinct ``(mul_addr, S_reg)`` companding points -- a ``mul`` of a
    sign-extended value whose product is then ``>>16`` (see _asr16_src_regs) --
    in code order.  Mono codecs have 1; stereo render_fns 2.  (Dead sites past
    the function epilogue may be picked up when the scan window overruns into a
    neighbouring fn, but they never execute, so the L/R split -- keyed on the
    addresses that actually fire -- ignores them.)"""
    insns = list(_md.disasm(bytes(mu.mem_read(fn_addr, n)), fn_addr))
    out = []; muls = []; last_sxth = None
    for ins in insns:
        if ins.mnemonic == "sxth":
            last_sxth = ins.op_str.split(",")[0].strip()
            continue
        if ins.mnemonic == "mul":
            regs = [t.strip() for t in ins.op_str.replace(",", " ").split()]
            muls.append((ins.address, regs[0], regs, last_sxth))
            continue
        seen = [o[0] for o in out]
        for src in _asr16_src_regs(ins):
            for addr, mdst, regs, sx in reversed(muls):
                if mdst == src and sx in regs and sx in _UCREG and addr not in seen:
                    out.append((addr, _UCREG[sx]))
                    break
    return out


def _own_captures(emu, rec):
    """Name *rec* (a :class:`GenRecover` / :class:`StereoRecover`) to *emu* as
    an owner of capture hooks, so a whole-sound decode on it can take them off
    (:func:`drop_captures`)."""
    owners = getattr(emu, "_capture_owners", None)
    if owners is None:
        owners = emu._capture_owners = []
    owners.append(rec)


def _drop_captures(rec):
    """Take *rec*'s capture hooks off its emulator; its next recovery puts
    them back (``_hooked`` is emptied with them)."""
    for h in rec._handles:
        if isinstance(h, tuple):
            rec.emu.del_hook(h[1])
        else:
            rec.mu.hook_del(h)
    rec._handles = []
    rec._hooked = set()


def drop_captures(emu):
    """Take every recovery's capture hooks off *emu* (PAD-609).

    A capture hook is a Python call on every output sample, and once a
    recovery installed it, it stayed on for everything else the emulator ran:
    the full decode that checks each encoded sound (``_verify_encoded``) paid
    one for every sample of every song, 86 million calls and about two minutes
    of a Godzilla build with 11 modes' music.  Nothing reads what a decode
    captures, so a decode takes them off and the next recovery puts them back."""
    for rec in getattr(emu, "_capture_owners", None) or ():
        if rec._handles:
            _drop_captures(rec)


class GenRecover:
    """Mono keystream recovery + analytic encode, driven on a booted emulator."""

    def __init__(self, emu):
        self.emu = emu
        self.mu = emu.mu
        emu.setup_decode()
        self._cap = []
        self._capreg = None
        self._hooked = set()
        self._handles = []
        _own_captures(emu, self)
        self.qmul = emu.qmul(1)
        self._calib = {}   # (scale, chan, band?) -> (dom_mul_addr, S_reg, body_word_delta)

    def _install_hook(self, mul_addr):
        if mul_addr in self._hooked:
            return
        # The capture fires once per output sample; read the companding register
        # straight through the unicorn C API when available (the slow Python
        # reg_read wrapper is ~30% of recovery time -- see emulator.fast_reg_read),
        # else fall back to the portable mu.reg_read path.
        fast = self.emu.fast_reg_read
        if fast is not None:
            rr, uch = fast
            buf = ctypes.c_uint64(0); pbuf = ctypes.byref(buf)

            def cap(uc, address, size, ud):
                rr(uch, self._capreg, pbuf)
                self._cap.append(buf.value & 0xffff)
            self._handles.append(
                self.mu.hook_add(UC_HOOK_CODE, cap, begin=mul_addr, end=mul_addr))
        else:
            def cap(eng):
                self._cap.append(eng.mu.reg_read(self._capreg))
            self.emu.add_hook(mul_addr, cap)
            self._handles.append(("extra", mul_addr))
        self._hooked.add(mul_addr)

    def _drive_decode(self, p, cursor, body_u16):
        """Run one codec decode from ``cursor`` over the ``body_u16`` probe (no
        capture; the caller installs its own hooks).  The probe is written at the
        block's body base and a margin BEFORE it is filled with the probe's first
        value: the first output sample of a block reads body word ``base-1`` (the
        per-build body-word offset, see :meth:`_calibrate`), so without the margin
        that sample's keystream would be recovered from stale memory."""
        emu = self.emu; mu = self.mu
        decode_fn = emu.recover_entry(p)   # resolved audio slot (generic) / decode_fn (validated)
        arr = np.asarray(body_u16, dtype="<u2")
        band = int(p.get("band", 0))
        st = int(p["stride"]) if band else 1
        if st > 1:
            # one variant of a multi-band record: every lane of a frame gets
            # the probe word, so whichever lane the band reads sees it
            arr = np.repeat(arr.ravel(), st)
        R = max(0, 2 * st * cursor - 400 * st)
        emu._ensure_body(_algn(R + 0x4000 * st))
        pv = int(arr.ravel()[0]) & 0xffff if arr.size else 0
        fill = struct.pack("<H", pv)
        marg = min(R, 0x80)
        mu.mem_write(emu.BB + R - marg, fill * ((marg + 0x1000) // 2))
        if R == 0:
            # First block: base == BB, so the margin must sit BELOW the buffer
            # (delta=-1 keys read word base-1 for sample 0).  Without it that
            # sample's keystream was recovered from stale memory and the clip
            # in encode_sound had to discard enc[0] as garbage.
            emu.ensure_bb_margin()
            mu.mem_write(emu.BB - 0x80, fill * (0x80 // 2))
        mu.mem_write(emu.BB + R, arr.tobytes())
        mu.mem_write(emu.OBJ_VA, emu._build_obj(p))
        mu.mem_write(emu.VOICE_VA, emu._voice(1, band))
        emu.st["R"] = R; emu.st["k"] = R
        mu.mem_write(emu.VOICE_VA + 0xc, struct.pack("<I", cursor))
        mu.mem_write(emu.ACC, b"\x00" * 0x8000)
        mu.reg_write(UC_ARM_REG_R0, emu.VOICE_VA)
        mu.reg_write(UC_ARM_REG_R1, emu.ACC + 0x80)
        mu.reg_write(UC_ARM_REG_R2, VOL[1])
        mu.reg_write(UC_ARM_REG_SP, emu.STK + emu.STKSZ - 0x80000)
        mu.reg_write(UC_ARM_REG_LR, emu.LAND)
        mu.emu_start(decode_fn, emu.LAND, count=20_000_000)

    def _calibrate(self, p):
        """Resolve, per ``(scale, chan)``, the codec's DOMINANT companding site
        and its body-word offset ``delta`` (output sample ``i`` reads body word
        ``i + delta``).  Both vary by build:

          * ``_find_companding_all`` returns several companding sites in code
            order; on some builds the *first* one sits in a not-executed path and
            fires 0x (its captured keystream is empty/garbage).  Pick the site
            that actually fires (the most-fired).
          * the body pointer is set ``base + (voice[0x20]-1)`` words on some
            builds (delta = -1) and ``base`` on others (delta = 0), so a
            contiguous re-encode is one word off on the former.

        Two cheap probe decodes (one zeros, one single-marker), cached."""
        if "band" not in p and bands_of(p) > 1:
            p = band_params(p, 1)
        # a variant's body offset differs from a plain sound's of the same key
        key = (p["scale"], p["chan"], bool(p.get("band")))
        if key in self._calib:
            return self._calib[key]
        emu = self.emu
        fn = emu.recover_entry(p)
        comps = _find_companding_all(emu.mu, fn)
        if not comps:
            raise RuntimeError("companding mul not found in 0x%x" % fn)
        # decode #1 (zeros): count fires + capture each site's S (= K there).
        caps = {a: [] for a, _ in comps}
        for a, reg in comps:
            def mk(addr, rr):
                def cb(eng):
                    caps[addr].append(eng.mu.reg_read(rr) & 0xffff)
                return cb
            emu.add_hook(a, mk(a, reg))
        self._drive_decode(p, 200, np.zeros(260, np.uint16))
        for a, _ in comps:
            emu.del_hook(a)
        dom_addr, sreg = max(comps, key=lambda ar: len(caps[ar[0]]))
        K = caps[dom_addr]
        # decode #2 (body words = 0xFFFF at TWO positions): each marked sample
        # satisfies S^K == 0xFFFF exactly (0xFFFF is rotate-invariant), and the
        # pair q2-q1 apart identifies delta even when an unrelated sample
        # collides on 0xFFFF by chance -- see _delta_from_hits.
        marker = np.zeros(260, np.uint16)
        marker[DELTA_Q1] = 0xFFFF
        marker[DELTA_Q2] = 0xFFFF
        capm = []
        emu.add_hook(dom_addr, lambda eng: capm.append(eng.mu.reg_read(sreg) & 0xffff))
        self._drive_decode(p, 200, marker)
        emu.del_hook(dom_addr)
        hits = [i for i in range(min(len(capm), len(K)))
                if (capm[i] ^ K[i]) & 0xffff == 0xffff]
        delta = _delta_from_hits(hits)
        self._calib[key] = (dom_addr, sreg, delta)
        return self._calib[key]

    def _decode_block_capture(self, p, cursor, body_u16):
        dom_addr, sreg, _delta = self._calibrate(p)
        self._capreg = sreg
        self._install_hook(dom_addr)
        self._cap = []
        self._drive_decode(p, cursor, body_u16)
        return list(self._cap)

    def recover_block(self, p, cursor, n=200):
        """Return ``(K, rb)`` exact keystream for the block at ``cursor``."""
        zeros = np.zeros(n + 4, dtype=np.uint16)
        ones = np.ones(n + 4, dtype=np.uint16)
        s0 = self._decode_block_capture(p, cursor, zeros)   # S = K
        s1 = self._decode_block_capture(p, cursor, ones)    # S = ROR16(1, rb) ^ K
        m = min(n, len(s0), len(s1))
        K = np.array([v & 0xffff for v in s0[:m]], dtype=np.int64)
        S1 = np.array([v & 0xffff for v in s1[:m]], dtype=np.int64)
        rb = _onehot_rb((S1 ^ K) & 0xffff)
        return K, rb

    def encode_run(self, p, jobs):
        """``[(k, m, words), ...]`` for *jobs* ``[(k, cursor, seg, None),
        ...]``: :meth:`recover_block` and :meth:`encode_block` of each, the
        keystream recovered a batch of blocks at a time (PAD-2451) wherever
        the first block's comes out the same both ways."""
        out = {}
        if len(jobs) >= BATCH_MIN:
            k0, cursor, seg0 = jobs[0][:3]
            K0, rb0 = self.recover_block(p, cursor, n=len(seg0))
            dom_addr, sreg, _delta = self._calibrate(p)
            caps = _batched_captures(self.emu, p, [(dom_addr, sreg)],
                                     ((0,), (1,)), jobs)
            recs = {}
            for k, _cursor, seg in (j[:3] for j in jobs):
                if k in caps:
                    (s0,), (s1,) = caps[k]
                    m = min(len(seg), len(s0), len(s1))
                    recs[k] = (s0[:m].astype(np.int64), s1[:m].astype(np.int64))
            if k0 in recs:
                ks = list(recs)
                K = np.concatenate([recs[k][0] for k in ks])
                rb = _onehot_rb(np.concatenate([recs[k][1] for k in ks]) ^ K)
                if (len(recs[k0][0]) == len(K0)
                        and np.array_equal(K[:len(K0)], K0)
                        and np.array_equal(rb[:len(K0)], rb0)):
                    segs = {j[0]: j[2] for j in jobs}
                    ms = [len(recs[k][0]) for k in ks]
                    enc, _ = self.encode_block(
                        np.concatenate([segs[k][:m] for k, m in zip(ks, ms)]),
                        K, rb)
                    out = dict(zip(ks, np.split(enc, np.cumsum(ms)[:-1])))
        done = []
        for k, cursor, seg in (j[:3] for j in jobs):
            enc = out.get(k)
            if enc is None:
                K, rb = self.recover_block(p, cursor, n=len(seg))
                enc, _ = self.encode_block(seg[:len(K)], K, rb)
            done.append((k, len(enc), enc))
        return done

    def encode_block(self, target, K, rb):
        S, err = _invG(target, self.qmul)
        body16 = _rolv((S ^ K.astype(np.int64)) & 0xffff,
                       rb.astype(np.int64)).astype(np.uint16)
        return body16, err

    def encode_sound(self, p, target, blocks=None):
        """Full size-neutral mono body bytes that re-decode to ``target``.

        *blocks*, when given, is :meth:`.parallel.BlockPool.blocks`: every
        block after the first is recovered and encoded by its workers
        (PAD-599), the first here so the calibration is this object's own.

        Returns ``(start_off, bytes)``: the byte window the hardware actually
        READS for this sound — ``body_off + 2*delta`` for ``delta < 0`` keys
        (output sample ``i`` reads body word ``i + delta``, so sample 0's word
        sits one word BELOW ``body_off`` on delta=-1 builds), ``body_off``
        otherwise.  Writing that whole window kills two real-machine clicks
        our emulated round-trips could never see (a tester, LZ cabinet
        recordings):

        * TAIL: the encode only covers the emitted range (length - BLOCK);
          the lead-out block past it can't be re-encoded, so the window is
          seeded from the ORIGINAL card bytes — raw zeros there decoded as a
          noise burst right after every replaced callout (lz_click.mp4).
        * HEAD: on delta=-1 keys the old fixed-at-``body_off`` window CLIPPED
          enc[0], leaving the stock word at ``body_off - 1`` — the machine
          decoded it as one full-amplitude stock sample right at the trigger,
          a per-slot tick in front of the replacement's fade-in
          (lz_click2.mp4: click follows the slot, never the content).  The
          shifted window writes that word.  Note it overlaps the LAST word of
          an adjacent predecessor's slot (sounds are packed back-to-back),
          which the machine ALSO renders — as the predecessor's final sample,
          with the predecessor's keystream, under which ``enc[0]`` decodes as
          a random up-to-full-scale spike (Elvira HoH spinner pair: an
          audible pop ending every full predecessor playback, even for a
          silent replacement).  The engine therefore re-picks that word
          jointly for both keystreams after this returns — see
          ``engine._resolve_shared_boundary``.

        A multi-band record (:func:`.emulator.bands_of`) takes *target* as its
        variants one after another, each ``length - BLOCK`` long as Extract
        writes them, and encodes every variant into its own lane of the
        record's whole body; a variant the target does not reach keeps its
        stock words."""
        nb = 1 if "band" in p else bands_of(p)
        if nb > 1 or p.get("band"):
            return self._encode_bands(p, target, nb, blocks)
        return self._encode_window(p, target, blocks)

    def _encode_bands(self, p, target, nb, blocks=None):
        """:meth:`encode_sound` for a multi-band record, or (``p["band"]``
        set) one variant of it: ``(body_off, the record's whole body)``."""
        length = p["length"]
        st = int(p["stride"])
        start = p["body_off"]
        words = np.frombuffer(self.emu.mm[start:start + 2 * st * length],
                              dtype="<u2").copy()
        tgt = np.asarray(target, np.int64)
        n = length - BLOCK
        if p.get("band"):
            jobs = [(int(p["band"]), tgt)]
        else:
            jobs = [(k, tgt[(k - 1) * n:k * n]) for k in range(1, nb + 1)]
        for k, seg in jobs:
            if len(seg) == 0:
                continue
            q = p if p.get("band") == k else band_params(p, k)
            # lane k - 1 of every frame, as a writable view of the body
            self._encode_window(q, seg, blocks, body=words[k - 1::st])
        return start, words.tobytes()

    def _encode_window(self, p, target, blocks, body=None):
        length = p["length"]
        _a, _r, delta = self._calibrate(p)
        d = min(delta, 0)
        start = p["body_off"] + 2 * d
        tgt = np.asarray(target, np.int64)
        if body is None:
            body = np.frombuffer(
                self.emu.mm[start:start + 2 * length], dtype="<u2").copy()
        elif d:
            raise RuntimeError("idx %d band %s: body offset %d, a variant reads "
                               "its own lane" % (p["idx"], p.get("band"), delta))
        nblk = (length + 199) // 200
        pre = None
        for k in range(nblk):
            g0 = 200 * k
            seg = tgt[g0:g0 + 200]
            if len(seg) == 0:
                break
            if k == 1 and blocks is not None:
                pre = blocks(p, [(j, 200 + 200 * j, tgt[200 * j:200 * j + 200],
                                  None)
                                 for j in range(1, nblk) if 200 * j < len(tgt)])
            if k == 1 and pre is None and nblk > BATCH_MIN:
                pre = {j: (m, w) for j, m, w in self.encode_run(
                    p, [(j, 200 + 200 * j, tgt[200 * j:200 * j + 200], None)
                        for j in range(1, nblk) if 200 * j < len(tgt)])}
            if pre is not None and k in pre:
                m, enc = pre[k]
            else:
                K, rb = self.recover_block(p, 200 + 200 * k, n=len(seg))
                m = len(K)
                enc, _ = self.encode_block(seg[:m], K, rb)
            lo = g0 + delta - d          # window-relative index of enc[0]
            s = max(0, -lo); e = min(m, length - lo)  # clip words out of range
            if s < e:
                body[lo + s:lo + e] = enc[s:e]
        self._encode_leadout(p, body, delta, d)
        return start, body.tobytes()

    def _encode_leadout(self, p, body, delta, d):
        """Encode the lead-out block to SILENCE instead of leaving stock bytes.

        The encode proper only covers the emitted range (``length - BLOCK``).
        v0.57.2 seeded the rest from the ORIGINAL card bytes because raw zeros
        there decoded as a noise burst -- but that means a replacement ends
        with up to 4.5 ms of the sound it REPLACED, once per trigger,
        regardless of what the user supplied.  Inaudible on most slots (median
        13 counts) but up to -10 dBFS on some (11% of Elvira HoH sounds exceed
        -40 dBFS).  Recovery does work there once the header length is
        extended (:func:`extend_length`), so encode it to silence -- the fitted
        target already fades to zero by the end of the emitted range, so the
        result is a clean silent tail.

        The last :data:`LEADOUT_MARGIN` frames stay stock so a delta<0
        successor's head word is never touched.  Any failure leaves the stock
        bytes exactly as before -- this can only improve on v0.57.2, never
        regress to the raw-zero noise burst.

        ``PAD_STERN_LEADOUT=stock`` (GUI: Advanced audio options) skips the
        silencing entirely -- the deliberate return to the v0.57.2..v0.71.0
        stock-scrap behavior, kept as an A/B lever for the click hunt
        (idx-scoped via :func:`experiment_covers`)."""
        if (os.environ.get("PAD_STERN_LEADOUT") == "stock"
                and experiment_covers(p)):
            return
        length = p["length"]
        n = length - BLOCK
        want = BLOCK - LEADOUT_MARGIN
        if n <= 0 or want <= 0:
            return
        pe = extend_length(p, BLOCK)
        if pe is None:
            return
        try:
            K, rb = self.recover_block(pe, 200 + n, n=want)
            m = min(len(K), want)
            if m <= 0:
                return
            enc, _ = self.encode_block(np.zeros(m, np.int64), K[:m], rb[:m])
        except Exception:
            return                       # keep stock bytes
        lo = n + delta - d               # window-relative index of frame n
        s = max(0, -lo); e = min(m, length - lo)
        if s < e:
            body[lo + s:lo + e] = enc[s:e]


def _put_frames(body, f0, f1, fr):
    """Frames ``f0..f1`` of a stereo body: the flat u0/u1 word array of a plain
    sound, or a multi-band variant's ``[frames, 2]`` view of its record."""
    if body.ndim == 2:
        body[f0:f1] = fr
    else:
        body[2 * f0:2 * f1] = fr.ravel()


class StereoRecover:
    """Stereo (joint L/R) keystream recovery + analytic encode."""

    def __init__(self, emu):
        self.emu = emu
        self.mu = emu.mu
        emu.setup_decode()
        self.qmul = emu.qmul(2)
        self._cap = []
        self._hooked = set()
        self._handles = []
        _own_captures(emu, self)
        self._calib = {}   # (scale, chan, band?) -> body_frame_delta
        self._comps = {}   # render_fn -> [(mul_addr, S_reg), ...] (capstone cache)
        # (scale, chan) -> needs the third (0,1) probe.  The u1 rotate ``bR`` is
        # ≡0 on every observed build (verified across all 32 scales), so after the
        # first block of a scale confirms it, later blocks drop that probe (~1.5x).
        # A build that ever shows bR≠0 keeps the full 3-probe recovery for that
        # scale -- self-validating, never an assumption baked in.
        self._three_probe = {}
        self._lr = None    # the last drive's (L, R) companding sites

    def _hook(self, addr, reg):
        key = (addr, reg)
        if key in self._hooked:
            return
        # Fires twice per output frame (L + R companding sites); read the register
        # through the unicorn C API when available, else the portable path.
        fast = self.emu.fast_reg_read
        if fast is not None:
            rr, uch = fast
            buf = ctypes.c_uint64(0); pbuf = ctypes.byref(buf)

            def cap(uc, address, size, ud, _a=addr, _r=reg):
                rr(uch, _r, pbuf)
                self._cap.append((_a, buf.value & 0xffff))
            self._handles.append(self.mu.hook_add(UC_HOOK_CODE, cap, begin=addr, end=addr))
        else:
            def cap(eng, _a=addr, _r=reg):
                self._cap.append((_a, eng.mu.reg_read(_r) & 0xffff))
            self.emu.add_hook(addr, cap)
            self._handles.append(("extra", addr))
        self._hooked.add(key)

    @staticmethod
    def _frame_body(nf, u0, u1):
        a = np.empty(2 * nf, dtype="<u2")
        a[0::2] = u0; a[1::2] = u1
        return a.tobytes()

    def _split_lr(self, cap):
        from collections import Counter
        cnt = Counter(a for a, _ in cap)
        self._lr = None
        if len(cnt) < 2:
            v = np.array([x for _, x in cap], dtype=np.int64)
            return v, v
        top = [a for a, _ in cnt.most_common(2)]
        firstpos = {a: next(i for i, (aa, _) in enumerate(cap) if aa == a) for a in top}
        Laddr, Raddr = self._lr = sorted(top, key=lambda a: firstpos[a])
        L = np.array([x for a, x in cap if a == Laddr], dtype=np.int64)
        R = np.array([x for a, x in cap if a == Raddr], dtype=np.int64)
        return L, R

    def _comps_for(self, render_fn):
        """Companding sites for ``render_fn``, cached.  The disassembly is
        identical every block (the firmware code never changes), so caching it
        avoids re-running capstone over 3 KB of code 3x per 200-sample block --
        which is ~70% of stereo re-encode time on a full-length song."""
        comps = self._comps.get(render_fn)
        if comps is None:
            comps = _find_companding_all(self.mu, render_fn, n=0xC00)
            if len(comps) < 2:
                raise RuntimeError("stereo render_fn must have >=2 companding pts")
            self._comps[render_fn] = comps
        return comps

    def _drive(self, p, cursor, body_bytes):
        emu = self.emu; mu = self.mu
        render_fn = emu.recover_entry(p)   # resolved audio slot (generic) / render_fn (validated)
        comps = self._comps_for(render_fn)
        for a, reg in comps:
            self._hook(a, reg)
        band = int(p.get("band", 0))
        OBJ = emu._build_obj(p); VOICE = emu._voice(2, band)
        nb = int(p["stride"]) // 2 if band else 1
        if nb > 1:
            # one variant of a multi-band record: every variant's pair of a
            # frame gets the probe frame, so whichever the band reads sees it
            body_bytes = np.repeat(
                np.frombuffer(body_bytes, dtype="<u4"), nb).tobytes()
        R = max(0, 4 * nb * cursor - 800 * nb)
        emu._ensure_body(_algn(R + 0x8000 * nb))
        # mirror the first frame into a margin BEFORE the base: the first sample
        # of a block reads body frame ``base-1`` on builds with a -1 frame offset
        # (see :meth:`_calibrate`), so it must see the probe, not stale memory.
        first = body_bytes[:4] if len(body_bytes) >= 4 else b"\x00\x00\x00\x00"
        marg = min(R, 0x80)
        mu.mem_write(emu.BB + R - marg, first * (marg // 4))
        if R == 0:
            # First block: the margin must sit BELOW BB (see the mono driver).
            emu.ensure_bb_margin()
            mu.mem_write(emu.BB - 0x80, first * (0x80 // 4))
        mu.mem_write(emu.BB + R, b"\x00" * (0x2000 * nb))
        mu.mem_write(emu.BB + R, body_bytes)
        mu.mem_write(emu.OBJ_VA, OBJ); mu.mem_write(emu.VOICE_VA, VOICE)
        emu.st["R"] = R; emu.st["k"] = R
        mu.mem_write(emu.VOICE_VA + 0xc, struct.pack("<I", cursor))
        mu.mem_write(emu.ACC, b"\x00" * 0x8000)
        r1 = emu.ACC + 0x80
        mu.reg_write(UC_ARM_REG_R0, emu.VOICE_VA)
        mu.reg_write(UC_ARM_REG_R1, r1)
        mu.reg_write(UC_ARM_REG_R2, VOL[2])
        mu.reg_write(UC_ARM_REG_SP, emu.STK + emu.STKSZ - 0x80000)
        mu.reg_write(UC_ARM_REG_LR, emu.LAND)
        self._cap = []
        mu.emu_start(render_fn, emu.LAND, count=30_000_000)
        return self._split_lr(self._cap)

    def _calibrate(self, p):
        """Body-frame offset ``delta`` (output sample ``i`` reads body frame
        ``i + delta``), cached per ``(scale, chan)``.  Same -1/0 split as the
        mono path (see :meth:`GenRecover._calibrate`); the live L/R companding
        sites are already picked by fire count in :meth:`_split_lr`."""
        if "band" not in p and bands_of(p) > 1:
            p = band_params(p, 1)
        key = (p["scale"], p["chan"], bool(p.get("band")))
        if key in self._calib:
            return self._calib[key]
        # nf must cover the second marker frame (see DELTA_Q2) with room for the
        # delta shift; the markers go in u0 of frames DELTA_Q1 / DELTA_Q2.
        nf = 60
        L0, _R0 = self._drive(p, 200, self._frame_body(nf, 0, 0))   # KL
        a = np.zeros(2 * nf, dtype="<u2")
        a[2 * DELTA_Q1] = 0xFFFF
        a[2 * DELTA_Q2] = 0xFFFF
        Lm, _Rm = self._drive(p, 200, a.tobytes())
        # Same two-marker rule as the mono path: a lone 0xFFFF collision between
        # unrelated keystream samples must not be read as the marker.
        hits = [i for i in range(min(len(L0), len(Lm)))
                if (int(Lm[i]) ^ int(L0[i])) & 0xffff == 0xffff]
        delta = _delta_from_hits(hits)
        self._calib[key] = delta
        return delta

    def encode_sound(self, p, targetL, targetR, blocks=None):
        """Full size-neutral stereo body bytes (interleaved u0/u1 per frame)
        that re-decode to ``(targetL, targetR)``.  *blocks*: as the mono
        :meth:`GenRecover.encode_sound`'s (PAD-599); the first block here also
        settles whether the scale needs its third probe, and the workers are
        told the answer.

        Returns ``(start_off, bytes)`` — the frame window the hardware reads,
        ``body_off + 4*delta`` on delta<0 keys so frame 0 (the trigger-time
        sample the machine plays FIRST) is actually written; see
        :meth:`GenRecover.encode_sound` for the head/tail click story (every
        delta=-1 sound observed on LZ 1.22.0 is stereo — scales 22/23/30 —
        so this path is where a tester's start-of-callout tick lived; their
        stock word below body_off decodes at 4k-16.5k of ~21.5k full scale).

        A multi-band record takes its variants one after another, as the
        mono :meth:`GenRecover.encode_sound` does."""
        nb = 1 if "band" in p else bands_of(p)
        if nb > 1 or p.get("band"):
            return self._encode_bands(p, targetL, targetR, nb, blocks)
        return self._encode_window(p, targetL, targetR, blocks)

    def _encode_bands(self, p, targetL, targetR, nb, blocks=None):
        """:meth:`encode_sound` for a multi-band record, or (``p["band"]``
        set) one variant of it: ``(body_off, the record's whole body)``."""
        length = p["length"]
        st = int(p["stride"])
        start = p["body_off"]
        words = np.frombuffer(self.emu.mm[start:start + 2 * st * length],
                              dtype="<u2").copy()
        frames = words.reshape(length, st)
        L = np.asarray(targetL, np.int64); R = np.asarray(targetR, np.int64)
        n = length - BLOCK
        if p.get("band"):
            jobs = [(int(p["band"]), L, R)]
        else:
            jobs = [(k, L[(k - 1) * n:k * n], R[(k - 1) * n:k * n])
                    for k in range(1, nb + 1)]
        for k, sl, sr in jobs:
            if len(sl) == 0:
                continue
            q = p if p.get("band") == k else band_params(p, k)
            # variant k's u0/u1 pair of every frame, as a writable view
            self._encode_window(q, sl, sr, blocks,
                                body=frames[:, 2 * (k - 1):2 * k])
        return start, words.tobytes()

    def _encode_window(self, p, targetL, targetR, blocks, body=None):
        length = p["length"]
        delta = self._calibrate(p)
        d = min(delta, 0)
        start = p["body_off"] + 4 * d
        L = np.asarray(targetL, np.int64); R = np.asarray(targetR, np.int64)
        if body is None:
            body = np.frombuffer(
                self.emu.mm[start:start + 4 * length],
                dtype="<u2").copy()      # interleaved u0, u1
        elif d:
            raise RuntimeError("idx %d band %s: body offset %d, a variant reads "
                               "its own pair" % (p["idx"], p.get("band"), delta))
        nblk = (length + 199) // 200
        pre = None
        for k in range(nblk):
            g0 = 200 * k
            segL = L[g0:g0 + 200]
            if len(segL) == 0:
                break
            if k == 1 and blocks is not None:
                pre = blocks(p, [(j, 200 + 200 * j, L[200 * j:200 * j + 200],
                                  R[200 * j:200 * j + 200])
                                 for j in range(1, nblk) if 200 * j < len(L)],
                             three=self._three_probe.get(
                                 (p["scale"], p["chan"])))
            if k == 1 and pre is None and nblk > BATCH_MIN:
                pre = {j: (m, w) for j, m, w in self.encode_run(
                    p, [(j, 200 + 200 * j, L[200 * j:200 * j + 200],
                         R[200 * j:200 * j + 200])
                        for j in range(1, nblk) if 200 * j < len(L)])}
            if pre is not None and k in pre:
                m, frame = pre[k]
            else:
                rec = self.recover_block(p, 200 + 200 * k, nf=len(segL))
                m = rec["m"]
                frame, _ = self.encode_block(L[g0:g0 + m], R[g0:g0 + m], rec)
            fr = frame.reshape(-1, 2)          # [m, 2] -> (u0, u1) per frame
            lo = g0 + delta - d          # window-relative index of frame 0
            s = max(0, -lo); e = min(m, length - lo)   # clip frames out of range
            if s < e:
                _put_frames(body, lo + s, lo + e, fr[s:e])
        self._encode_leadout(p, body, delta, d)
        return start, body.tobytes()

    def _encode_leadout(self, p, body, delta, d):
        """Stereo twin of :meth:`GenRecover._encode_leadout` -- encode the
        lead-out block to silence rather than shipping the replaced sound's
        own tail, keeping the last :data:`LEADOUT_MARGIN` frames stock so a
        delta<0 successor's head frame is never clobbered.  Any failure leaves
        the stock bytes.  ``PAD_STERN_LEADOUT=stock`` skips the silencing
        (see the mono twin for why; idx-scoped)."""
        if (os.environ.get("PAD_STERN_LEADOUT") == "stock"
                and experiment_covers(p)):
            return
        length = p["length"]
        n = length - BLOCK
        want = BLOCK - LEADOUT_MARGIN
        if n <= 0 or want <= 0:
            return
        pe = extend_length(p, BLOCK)
        if pe is None:
            return
        try:
            rec = self.recover_block(pe, 200 + n, nf=want)
            m = min(rec["m"], want)
            if m <= 0:
                return
            frame, _ = self.encode_block(np.zeros(m, np.int64),
                                         np.zeros(m, np.int64), rec)
            fr = frame.reshape(-1, 2)[:m]
        except Exception:
            return                       # keep stock bytes
        lo = n + delta - d
        s = max(0, -lo); e = min(m, length - lo)
        if s < e:
            _put_frames(body, lo + s, lo + e, fr[s:e])

    def recover_block(self, p, cursor, nf=200):
        key = (p["scale"], p["chan"])
        # (0,0) -> KL, KR ; (1,0) -> rbL, aR.  These two are always needed.
        L0, R0 = self._drive(p, cursor, self._frame_body(nf + 4, 0, 0))   # KL, KR
        La, Ra = self._drive(p, cursor, self._frame_body(nf + 4, 1, 0))   # rbL, aR
        three = self._three_probe.get(key)
        if three is False:
            # bR confirmed ≡0 for this scale (first block did the full check);
            # skip the (0,1) probe that only recovers it.
            m = min(nf, len(L0), len(La))
            bR = np.zeros(m, np.int64)
        else:
            Lb, Rb = self._drive(p, cursor, self._frame_body(nf + 4, 0, 1))  # bR
            m = min(nf, len(L0), len(La), len(Lb))
            bR = _onehot_rb((Rb[:m] ^ R0[:m]) & 0xffff)
            if three is None:
                # First block of this scale: remember whether bR is ever nonzero
                # so the rest of the song (and later sounds of the same scale) can
                # drop the third probe when it's the universal all-zero case.
                self._three_probe[key] = bool(np.any(bR))
        KL, KR = L0[:m], R0[:m]
        rbL = _onehot_rb((La[:m] ^ KL) & 0xffff)
        aR = _onehot_rb((Ra[:m] ^ KR) & 0xffff)
        return {"KL": KL, "rbL": rbL, "KR": KR, "aR": aR, "bR": bR, "m": m}

    def encode_run(self, p, jobs):
        """The mono :meth:`GenRecover.encode_run`'s twin: ``[(k, m, frames),
        ...]`` for *jobs* ``[(k, cursor, segL, segR), ...]``."""
        out = {}
        if len(jobs) >= BATCH_MIN:
            k0, cursor, seg0 = jobs[0][:3]
            ref = self.recover_block(p, cursor, nf=len(seg0))
            three = self._three_probe.get((p["scale"], p["chan"]))
            sites = self._comps_for(self.emu.recover_entry(p))
            order = [a for a, _r in sites]
            caps = {}
            if self._lr is not None:
                iL, iR = (order.index(a) for a in self._lr)
                caps = _batched_captures(
                    self.emu, p, sites,
                    ((0, 0), (1, 0)) + (((0, 1),) if three else ()), jobs)
            ks = [j[0] for j in jobs if j[0] in caps]
            if ks and ks[0] == k0:
                segs = {j[0]: j[2:4] for j in jobs}
                ms = [min([len(segs[k][0])]
                          + [min(len(pr[iL]), len(pr[iR])) for pr in caps[k]])
                      for k in ks]

                def side(probe, i):
                    return np.concatenate([caps[k][probe][i][:m] for k, m
                                           in zip(ks, ms)]).astype(np.int64)
                KL, KR = side(0, iL), side(0, iR)
                rec = {"KL": KL, "rbL": _onehot_rb(side(1, iL) ^ KL),
                       "KR": KR, "aR": _onehot_rb(side(1, iR) ^ KR),
                       "bR": (_onehot_rb(side(2, iR) ^ KR) if three
                              else np.zeros(len(KL), np.int64)),
                       "m": len(KL)}
                if ms[0] == ref["m"] and all(
                        np.array_equal(rec[n][:ms[0]], ref[n])
                        for n in ("KL", "rbL", "KR", "aR", "bR")):
                    tl, tr = (np.concatenate([segs[k][c][:m] for k, m
                                              in zip(ks, ms)]) for c in (0, 1))
                    frames, _ = self.encode_block(tl, tr, rec)
                    out = dict(zip(ks, np.split(frames, 2 * np.cumsum(ms)[:-1])))
        done = []
        for k, cursor, L, R in jobs:
            frame = out.get(k)
            if frame is None:
                rec = self.recover_block(p, cursor, nf=len(L))
                m = rec["m"]
                frame, _ = self.encode_block(L[:m], R[:m], rec)
            done.append((k, len(frame) // 2, frame))
        return done

    def encode_block(self, targetL, targetR, rec):
        m = rec["m"]
        SL, eL = _invG(np.asarray(targetL)[:m], self.qmul)
        SR, eR = _invG(np.asarray(targetR)[:m], self.qmul)
        u0 = _rolv((SL ^ rec["KL"]) & 0xffff, rec["rbL"])
        u1 = _rolv((SR ^ rec["KR"] ^ _rorv(u0, rec["aR"])) & 0xffff, rec["bR"])
        frame = np.empty(2 * m, dtype="<u2")
        frame[0::2] = u0; frame[1::2] = u1
        return frame, np.maximum(eL, eR)
