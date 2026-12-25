// PAD-2478: rows of a list that go somewhere else fly there. Copies of the rows, in a layer of their own that nothing can
// click or read out, travel to a line of the page (a merge) or from it back to their places (its Undo). transform and
// opacity only. A row out of view has nowhere to fly from; the line still lights up.
import { still } from "./motion.js";

export const MOST = 8;             // more rows than this at once is a blur
export const EACH = 40;            // ms between one row and the next
export const FLY_MS = 450;
const LIGHT_MS = 520;

const zoom = () => Number(document.documentElement.style.zoom) || 1;

// The steps of one row's way from box a to box b ({x, y}; b's row is drawn small). Pure: tests run it in Node.
export function rowPath(a, b, small = 0.4) {
  const far = Math.hypot(b.x - a.x, b.y - a.y);
  const mid = { x: a.x + (b.x - a.x) * 0.45, y: a.y + (b.y - a.y) * 0.45 - Math.min(30, far * 0.08) };
  const at = (p, s) => `translate(${Math.round(p.x)}px,${Math.round(p.y)}px) scale(${s})`;
  return [
    { transform: at(a, 1), opacity: 1, offset: 0, easing: "ease-out" },
    { transform: at(mid, 0.8), opacity: 1, offset: 0.5, easing: "ease-in" },
    { transform: at(b, small), opacity: 0.85, offset: 0.92 },
    { transform: at(b, small), opacity: 0, offset: 1 },
  ];
}
export const backwards = (steps) => steps.map((s, i) => ({ transform: s.transform, opacity: s.opacity, offset: 1 - s.offset,
  easing: ["ease-in", "ease-out"][i - 1] || "linear" })).reverse();

const box = (el) => { const z = zoom(), r = el.getBoundingClientRect(); return { x: r.left / z, y: r.top / z, w: r.width / z, h: r.height / z }; };

// Where a row is once the list has settled: rowslide.js may be moving it there right now, which its own box would show.
function placeOf(el, scroller) {
  const up = el.offsetParent, b = box(up), s = up === scroller;
  return { x: b.x + up.clientLeft + el.offsetLeft - (s ? up.scrollLeft : 0), y: b.y + up.clientTop + el.offsetTop - (s ? up.scrollTop : 0),
           w: el.offsetWidth, h: el.offsetHeight };
}

// copies of the rows of *list* (the element round a Table) with these keys that are in view, and where they are
export function pickUp(list, keys) {
  const scroller = list && !still() && list.querySelector(".scroller");
  if (!scroller) return [];
  const want = new Set(keys), view = box(scroller), head = scroller.querySelector(".th");
  const top = view.y + (head ? box(head).h : 0), out = [];
  for (const el of scroller.querySelectorAll("[data-rk]")) {
    if (out.length === MOST) break;
    const b = placeOf(el, scroller);
    if (!want.has(el.dataset.rk) || b.y + b.h / 2 < top || b.y + b.h / 2 > view.y + view.h) continue;
    const copy = el.cloneNode(true);
    copy.removeAttribute("data-rk");
    copy.classList.remove("sel", "click", "row-set", "row-landed");
    copy.style.top = copy.style.left = copy.style.right = "0";
    out.push({ el, copy, ...b });
  }
  return out;
}

function layer() {
  const el = document.createElement("div");
  el.className = "row-flight";
  el.setAttribute("aria-hidden", "true");
  el.inert = true;
  document.body.appendChild(el);
  return el;
}

function light(host, line, after) {
  const b = box(line);
  const el = document.createElement("div");
  el.className = "row-flight-light";
  el.style.cssText = `left:${b.x - 6}px;top:${b.y - 3}px;width:${b.w + 12}px;height:${b.h + 6}px`;
  el.appendChild(document.createElement("i"));
  host.appendChild(el);
  const how = { duration: LIGHT_MS, delay: after, easing: "ease-out", fill: "both" };
  el.animate([{ opacity: 0 }, { opacity: 1, offset: 0.25 }, { opacity: 0 }], how);
  return el.firstChild.animate([{ transform: "translateX(-100%)" }, { transform: "translateX(100%)" }], how);
}

// *rows*: pickUp's answer. *way*: "in" (from the list to *line*) or "back".
export function fly(rows, line, way) {
  if (!line || still()) return;
  const host = layer(), to = box(line);
  const runs = rows.map((r, i) => {
    const el = document.createElement("div");
    el.className = "tbl row-flight-row";
    el.style.width = r.w + "px";
    el.style.height = r.h + "px";
    el.appendChild(r.copy);
    host.appendChild(el);
    const steps = rowPath(r, to), how = { duration: FLY_MS, delay: i * EACH, fill: "both" };
    // the row itself shows once its copy has landed on it
    if (way === "back" && r.el) r.el.animate([{ opacity: 0 }, { opacity: 0 }], { duration: FLY_MS * 0.92 + i * EACH });
    return el.animate(way === "back" ? backwards(steps) : steps, how);
  });
  runs.push(light(host, line, way === "back" || !rows.length ? 0 : FLY_MS * 0.8));
  const over = () => host.remove();
  Promise.all(runs.map((a) => a.finished)).then(over, over);
}
