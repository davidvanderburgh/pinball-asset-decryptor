// PAD-2619: what a Twitch vote's page shows and when: who leads, how far the ring has run, the draw between tied choices
// and the winner's moment.  No page in here, so the tests run it as it is.

export const OFF = 400;                   // ms: a clock this near the page's own is the same one, so the ring runs on smoothly
export const SOON = 5;                    // the last seconds stand out
export const MOMENT = 4000;               // how long the winner has the page
export const MOMENT_TIE = 5500;           // ...and with a tie to read about

/** The choices in front, of [[name, votes]...]: {first: [indexes], tied}.  Nobody leads before the first vote. */
export function lead(opts) {
  const most = Math.max(0, ...opts.map((o) => o[1]));
  const first = most ? opts.map((o, i) => (o[1] === most ? i : -1)).filter((i) => i >= 0) : [];
  return { first, tied: first.length > 1 };
}

/** One more look at the lead.  was: {sole, took} of the look before ({} at first); took is the choice that has just gone past
    another one, -1 when none did.  Getting back in front after a tie is not that. */
export function follow(was, now) {
  const before = was.sole == null ? -1 : was.sole;
  const sole = now.first.length === 1 ? now.first[0] : now.first.length ? before : -1;
  return { sole, took: now.first.length === 1 && before >= 0 && sole !== before ? sole : -1 };
}

/** How much of the ring is left, 0 to 1. */
export function share(leftMs, seconds) {
  return seconds > 0 ? Math.min(1, Math.max(0, leftMs / (seconds * 1000))) : 0;
}

/** When the vote ends by the page's clock.  ends: what the page went by until now (0: nothing), now, leftMs: the app's word. */
export function endsAt(ends, now, leftMs) {
  const told = now + leftMs;
  return ends && Math.abs(ends - told) <= OFF ? ends : told;
}

/** The light's way over the tied choices, [{at, ms}...]: slower and slower, about 1.2 s, and it stops on the winner. */
export function drawSteps(tied, win) {
  const n = tied.length, to = tied.indexOf(win);
  if (n < 2 || to < 0) return [];
  const hops = Math.ceil(8 / n) * n + 1;                    // whole rounds, so starting on the winner ends on it
  const times = Array.from({ length: hops }, (_x, i) => 1 + 3 * (i / (hops - 1)) ** 2);
  const all = times.reduce((a, b) => a + b, 0);
  return times.map((x, i) => ({ at: tied[(to + i) % n], ms: Math.round(1200 * x / all) }));
}

/** Whether the vote that just ended has its moment here: once, and only on a page that saw it open.  seen: {open, shown}, the
    ids of the vote this page saw open and of the last one shown; it is brought up to date. */
export function momentDue(seen, id, state) {
  if (state === "open") seen.open = id;
  if (state !== "won" || seen.open !== id || seen.shown === id) return false;
  seen.shown = id;
  return true;
}
