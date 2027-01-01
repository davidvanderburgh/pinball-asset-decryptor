// PAD-2298 / PAD-2478: two clips playing one over the other in a wipe. The leader has the clock and the sound; the other
// is kept on the same moment, muted. rate: the leader's own speed against the other's time (PAD-1232). pace: the speed
// both run at, for two copies of one clip (PAD-2766).

// where the follower should be, and how it gets there (pure: tests/test_pad2478_compare_wipe.py runs it in Node)
export function followStep(at, end, lead, paused, rate = 1) {
  const want = lead / rate;
  const to = Math.min(want, end);
  const off = to - at;
  // paused, or the follower is the shorter: it holds the frame
  if (paused || want >= end) return { hold: true, jump: Math.abs(off) > 0.01 ? to : null, speed: 1 };
  // a small drift is run off, not jumped: a jump shows
  return { hold: false, jump: Math.abs(off) > 0.3 ? to : null,
           speed: Math.abs(off) > 0.02 ? 1 + Math.max(-0.2, Math.min(0.2, off * 2)) : 1 };
}

export function follow(o, r, rate = 1, pace = 1) {
  if (!o || !r || !o.duration) return;
  const s = followStep(o.currentTime, Math.max(0, o.duration - 0.04), r.currentTime, r.paused, rate);
  if (s.hold) {
    if (!o.paused) o.pause();
  } else {
    o.playbackRate = s.speed * pace;
  }
  if (s.jump !== null) o.currentTime = s.jump;
  if (!s.hold && o.paused) { const p = o.play(); if (p && p.catch) p.catch(() => {}); }
}
