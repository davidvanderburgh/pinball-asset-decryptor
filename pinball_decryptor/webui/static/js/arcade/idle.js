// When the screensaver may come up (PAD-2541). Sums only, so they can be checked without a page.
export const WAIT = 10 * 60 * 1000;

// an emulator tab with a game up, or on its way up or down
export function emulating(all) {
  return Object.keys(all).some((ns) => {
    if (!ns.startsWith("emulate")) return false;
    const s = all[ns] || {}, v = s.vals || {}, word = v.state;
    return !!(s.up || s.busy || v.busy || (word && word !== "—" && !/^Not running/.test(word)));
  });
}
// what keeps it away: work the user may be watching, or something on the page waiting for an answer
export function occupied(all, page) {
  return !!((all.shell || {}).running || emulating(all) || page.menu || page.overlay || page.playing || page.hidden || page.still);
}
// whether to show it now; `last` is when the app was last touched or busy
export const due = (now, last, on, busy) => !!on && !busy && now - last >= WAIT;
