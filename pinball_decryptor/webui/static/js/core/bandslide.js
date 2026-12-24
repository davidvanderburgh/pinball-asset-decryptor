// The size bar's bands slide when an image is added to the card or taken away (PAD-2351).  The movement itself is a CSS
// transition on each band's width; this works out which bands are on the bar while it runs.

// How long a band that is going stays on the bar: a little over the transition (--dur-slow), so it has shut by then.
export const GONE_MS = 300;

// shown: the bands on the bar now; next: the ones just measured.  Both are [{ key, pct, ... }].  Returns next with every
// band that has gone kept in its place at no width (gone: true), and every new one marked (fresh: true) to open from
// nothing.  A bar that shares no image with the one before it is another card, so nothing slides there.
export function slideBands(shown, next) {
  const image = (b) => b.kind === "image" && !b.gone;
  const had = new Set((shown || []).map((b) => b.key));
  const live = new Set((shown || []).filter(image).map((b) => b.key));
  if (!next.some((b) => image(b) && live.has(b.key))) return next;
  const out = next.map((b) => (had.has(b.key) ? b : { ...b, fresh: true }));
  const now = new Set(next.map((b) => b.key));
  shown.forEach((b, i) => {
    if (now.has(b.key)) return;
    const before = i ? out.findIndex((o) => o.key === shown[i - 1].key) : -1;
    out.splice(before + 1, 0, { ...b, pct: 0, gone: true, fresh: false });
  });
  return out;
}

export const bandSig = (bands) => bands.map((b) => `${b.key}=${b.pct}/${b.saved_pct || 0}`).join("|");
