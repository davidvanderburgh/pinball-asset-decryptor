// A stylesheet of css/tabs, once, when something on it is first shown.
const cssDone = new Map();         // href -> a promise: the sheet is in (or could not be read)
export function loadCss(href) {
  if (cssDone.has(href)) return cssDone.get(href);
  const l = document.createElement("link");
  const done = new Promise((ok) => { l.onload = l.onerror = ok; });
  cssDone.set(href, done);
  l.rel = "stylesheet"; l.href = href;
  document.head.appendChild(l);
  return done;
}
