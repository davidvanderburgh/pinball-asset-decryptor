// PAD-2638: a player keeps its connection to the app until it is emptied, on the page or not, and the window has only
// six: a few clips replaced, and no click got through any more.  A <video> or <audio> that has left the page is emptied
// here, whichever tab it was on.

const WAIT_MS = 1000;       // a moved list or a fade out puts a player back, or keeps it a moment longer

export function letGo(el) {
  try {
    el.pause();
    if (!el.hasAttribute("src")) return;
    el.removeAttribute("src");
    el.load();
  } catch (e) { /* nothing was loaded */ }
}

export function playersIn(nodes) {
  const out = [];
  for (const n of nodes) {
    if (n.nodeType !== 1) continue;
    if (n.matches("video, audio")) out.push(n);
    else out.push(...n.querySelectorAll("video, audio"));
  }
  return out;
}

export function startLetGo(root = document.body) {
  new MutationObserver((records) => {
    const left = records.flatMap((r) => playersIn(r.removedNodes));
    if (left.length) setTimeout(() => { for (const el of left) if (!el.isConnected) letGo(el); }, WAIT_MS);
  }).observe(root, { childList: true, subtree: true });
}
