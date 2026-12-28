// A light on one place of the page and a card beside it, one step after another (PAD-2606). Two kinds:
//
//   Walk     tells: the page is dimmed and takes no clicks, Next goes on. The video mode editor's tour.
//   ShowMe   waits: the page stays usable, and the walk goes on when the user has done the step on the real control.
//            Started from a task of the Getting started page with startShowMe(task); its steps are core/walk_steps.js.

import { html, useEffect, useLayoutEffect, useRef, useState, Icon, cx, pageZoom } from "./ui.js";
import { state, useNs } from "./store.js";
import { call } from "./rpc.js";
import { still } from "./motion.js";
import { Runner, nextTask, placeCard, stepsFor, topKind, TOP_SAYS, viewOf } from "./walk_steps.js";

const PAD = 8, W = 340;

// The window, and a place in it, in the page's own px: at 125% a rect is in screen px and a style is not.
const windowSize = () => { const z = pageZoom(); return { vw: window.innerWidth / z, vh: window.innerHeight / z }; };
function boxOf(el) {
  if (!el) return null;
  const z = pageZoom(), r = el.getBoundingClientRect();
  // only what is on the screen: a place cut off by the window's edge is lit as far as it shows
  const l = Math.max(0, r.left), t = Math.max(0, r.top);
  const w = Math.min(window.innerWidth, r.right) - l, h = Math.min(window.innerHeight, r.bottom) - t;
  return w >= 12 && h >= 12 ? { l: l / z, t: t / z, w: w / z, h: h / z } : null;
}
const sameBox = (a, b) => a === b || !!(a && b && ["l", "t", "w", "h"].every((k) => Math.abs(a[k] - b[k]) < 0.5));

// Where `find()`'s element is, kept true: docks resize, folds move, a page still rising into place lands (PAD-2294).
function useBox(find, deps, every = 400) {
  const [box, setBox] = useState(null);
  useLayoutEffect(() => {
    const place = () => { const b = boxOf(find()); setBox((was) => (sameBox(was, b) ? was : b)); };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    const soon = setTimeout(place, 200), t = setInterval(place, every);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); clearInterval(t); clearTimeout(soon); };
  }, deps);
  return box;
}

const Spot = ({ box, cls }) => html`<div class=${cx("walk-spot", cls)} style=${{ left: box.l - PAD + "px", top: box.t - PAD + "px",
  width: box.w + 2 * PAD + "px", height: box.h + 2 * PAD + "px" }}></div>`;

const Dots = ({ i, n }) => (n > 1 ? html`<div class="walk-dots" aria-hidden="true">${Array.from({ length: n }, (_, k) =>
  html`<span key=${k} class=${cx("walk-dot", k === i && "on", k < i && "done")}></span>`)}</div>` : null);

const Btn = ({ kind, onClick, children }) => html`<button type="button" class=${cx("btn sm", kind)} onClick=${onClick}>${children}</button>`;

// ------------------------------------------------------------------ it tells
// `steps`: [{at: a selector inside root, "" for the middle of the window, head, say}].
// Keys: Right or Enter the next step, Left the one before, Esc skip.
export function Walk({ root, steps, label, skip = "Skip the tour", onClose }) {
  const [i, setI] = useState(0);
  const step = steps[Math.min(i, steps.length - 1)];
  const last = i >= steps.length - 1;
  const box = useBox(() => step.at && root && root.querySelector(step.at), [i, root]);
  useEffect(() => {
    const kd = (ev) => {
      const go = { Escape: onClose, ArrowRight: () => (last ? onClose() : setI((n) => n + 1)), ArrowLeft: () => setI((n) => Math.max(0, n - 1)) };
      const f = go[ev.key === "Enter" ? "ArrowRight" : ev.key];
      if (f) { ev.preventDefault(); ev.stopPropagation(); f(); }
    };
    window.addEventListener("keydown", kd, true);
    return () => window.removeEventListener("keydown", kd, true);
  }, [last, onClose]);
  const { vw, vh } = windowSize();
  const pos = placeCard(box, W, 190, vw, vh);
  return html`<div class="walk" role="dialog" aria-modal="true" aria-label=${label}>
    ${box ? html`<${Spot} box=${box} />` : html`<div class="walk-dim"></div>`}
    <div class="walk-card" style=${{ left: pos.left + "px", top: pos.top + "px", width: W + "px" }}>
      <div class="walk-head"><span class="walk-ic"><${Icon} name=${i === 0 ? "star" : "info"} /></span><b>${step.head}</b>
        <span class="mono small muted">${i + 1} / ${steps.length}</span></div>
      <div class="walk-say">${step.say}</div>
      <${Dots} i=${i} n=${steps.length} />
      <div class="walk-foot">
        ${last ? null : html`<${Btn} kind="ghost" onClick=${onClose}>${skip}<//>`}
        <span class="sp"></span>
        ${i > 0 ? html`<${Btn} onClick=${() => setI(i - 1)}>Back<//>` : null}
        ${last ? html`<${Btn} kind="primary" onClick=${onClose}>Done<//>`
          : html`<${Btn} kind="primary" onClick=${() => setI(i + 1)}>Next<//>`}
      </div>
    </div>
  </div>`;
}

// ------------------------------------------------------------------ it waits
let begin = () => {};
export const startShowMe = (task) => begin(task);

const seen = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const findFirst = (at) => { for (const sel of at) for (const el of document.querySelectorAll(sel)) if (seen(el)) return el; return null; };

// The dialog on top of the page, unless the step is about something in it.
function askingBox(target) {
  const up = [...document.querySelectorAll(".scrim")].filter(seen);
  const top = up[up.length - 1];
  return top && !(target && top.contains(target)) ? top.querySelector(".modal") || top : null;
}

const BUSY = "[role=progressbar], .prog, .spin";
const TICK = 200, PICK_EVERY = 800, LOST_MS = 3000;
const PICKING = ["audio", "video", "images", "text"];

export function ShowMe() {
  const [run, setRun] = useState(null);                   // {task, runner} of the walk on the screen
  const [, draw] = useState(0);
  const [leaving, setLeaving] = useState(false);
  const live = useRef({ picked: {} }).current;            // what the last look at the app found
  const card = useRef(null);
  const look = () => ({ ...state, picked: live.picked, has: (sel) => !!findFirst([sel]) });

  const start = async (task) => {
    if (!task) return;
    await call("shellx.show_me_begin");
    Object.assign(live, { picked: {}, polled: 0, step: "", pos: null, came: 0 });
    setLeaving(false);
    setRun({ task, runner: new Runner(stepsFor(task.id), look(), Date.now()) });
  };
  begin = start;
  const over = (then) => { setRun(null); setLeaving(false); call("shellx.show_me_end"); if (then) start(then); };
  const leave = async (putBack) => { setRun(null); setLeaving(false); await call("shellx.show_me_leave", putBack); };
  const askLeave = async () => {
    const n = await call("shellx.show_me_changed").catch(() => ({}));
    if (Object.values(n || {}).some((v) => v > 0)) setLeaving(true); else leave(false);
  };

  useEffect(() => {
    if (!run) return undefined;
    let gone = false;
    const tick = () => {
      const { runner } = run, now = Date.now(), S = look();
      const v = viewOf(runner.step, S);
      if (PICKING.includes(v.tab) && now - live.polled >= PICK_EVERY && !live.polling) {
        live.polling = true;
        call("shellx.show_me_changed").then((n) => { if (n) live.picked = n; }).catch(() => {})
          .then(() => { live.polling = false; live.polled = Date.now(); });
      }
      const el = findFirst(v.at);
      live.el = el;
      live.asking = askingBox(el);
      runner.tick(S, now, !!live.asking || leaving);
      if (runner.over) { over(); return; }
      if (live.step !== runner.step) {                    // a new step: its tab, and its control into view
        Object.assign(live, { step: runner.step, since: now, shown: false, came: now });
        const tab = viewOf(runner.step, S).tab;
        if (tab && (S.shell || {}).view === "mfr" && S.shell.tab !== tab) call("ui.select_tab", tab);
      }
      const at = findFirst(viewOf(runner.step, S).at);
      if (at) live.since = now;
      if (at && !live.shown) {
        live.shown = true;
        if (at.getBoundingClientRect().height < window.innerHeight * 0.6) at.scrollIntoView({ block: "nearest", inline: "nearest", behavior: still() ? "auto" : "smooth" });
      }
      live.lost = now - live.since > LOST_MS;
      if (!gone) draw((n) => n + 1);
    };
    tick();
    const t = setInterval(tick, TICK);
    return () => { gone = true; clearInterval(t); };
  }, [run, leaving]);

  // Esc leaves, unless it is closing a menu or a dialog, or somebody is typing
  useEffect(() => {
    if (!run) return undefined;
    const kd = (ev) => {
      if (ev.key !== "Escape" || ev.defaultPrevented || document.querySelector(".menu, .scrim")) return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || "")) return;
      ev.preventDefault();
      if (leaving) setLeaving(false); else askLeave();
    };
    window.addEventListener("keydown", kd);
    return () => window.removeEventListener("keydown", kd);
  }, [run, leaving]);

  const step = run && run.runner.step;
  const target = () => (step && !leaving ? live.asking || findFirst(viewOf(step, look()).at) : null);
  const box = useBox(target, [step, leaving], TICK);
  const [h, setH] = useState(190);
  useLayoutEffect(() => { if (card.current && Math.abs(card.current.offsetHeight - h) > 1) setH(card.current.offsetHeight); });
  if (!run || run.runner.over) return null;

  const S = look(), v = viewOf(step, S), { runner } = run, shell = S.shell || {};
  const ok = runner.ok, ask = live.asking && !leaving && !ok;
  const onTop = ask ? topKind(((S.modals || {}).open || []).slice(-1)[0], !!live.asking.querySelector(BUSY)) : "";
  const away = !ask && !leaving && v.tab && shell.view === "mfr" && shell.tab !== v.tab && !ok;
  const there = away ? (shell.tabs || []).find((t) => t.ns === v.tab) : null;
  const lit = !live.asking && !leaving && !away ? box : null;
  const { vw, vh } = windowSize();
  const w = Math.min(W, vw - 24);
  // a step's control often goes as it is used (a menu, the maker's page): the card stays where it was
  // for the tick, and until the next one is there
  const pos = !lit && !ask && !leaving && live.pos && (ok || Date.now() - live.came < 900) ? live.pos : placeCard(ask || lit ? box : null, w, h, vw, vh, { aside: !leaving });
  live.pos = pos;
  const { i, n } = runner.count(S);
  const then = v.end ? nextTask(step, S, ((S.shellx || {}).getting_started || {}).tasks) : null;
  const next = v.next || (live.lost && !v.wait && !v.end && !ask);
  return html`<div class="walk live">
    ${lit ? html`<${Spot} box=${lit} cls=${ok && "ok"} />` : null}
    <div class="walk-card" ref=${card} role="region" aria-label="Show me" data-step=${leaving ? "leaving" : v.id} style=${{ left: pos.left + "px", top: pos.top + "px", width: w + "px" }}>
      ${leaving ? html`<div class="walk-head"><span class="walk-ic"><${Icon} name="info" /></span><b>Keep what you picked?</b></div>
        <div class="walk-say" aria-live="polite">You picked something during this walk. Put it back, and it is as it was before.</div>
        <div class="walk-foot"><${Btn} kind="ghost" onClick=${() => setLeaving(false)}>Go on<//><span class="sp"></span>
          <${Btn} onClick=${() => leave(true)}>Put it back<//><${Btn} kind="primary" onClick=${() => leave(false)}>Keep it<//></div>`
      : html`<div class="walk-head"><span class=${cx("walk-ic", (ok || v.end) && !ask && "ok")}>${v.wait && !ok ? html`<span class="spin"></span>`
            : html`<${Icon} name=${(ok || v.end) && !ask ? "check" : "play"} />`}</span>
          <b>${ask && TOP_SAYS[onTop].head || v.head}</b><span class="mono small muted">${i + " / " + n}</span></div>
        ${runner.note && !ask ? html`<div class="walk-note" aria-live="polite">${runner.note}</div>` : null}
        <div class="walk-say" aria-live="polite">${ask ? TOP_SAYS[onTop].say || v.say : away ? "This step is on another tab." : v.say}</div>
        <${Dots} i=${i - 1} n=${n} />
        <div class="walk-foot">
          ${v.end || ask ? null : html`<${Btn} kind="ghost" onClick=${askLeave}>Leave<//>`}
          <span class="sp"></span>
          ${there ? html`<${Btn} kind="primary" onClick=${() => call("ui.select_tab", v.tab)}>${`Go to ${there.label}`}<//>`
            : v.end && !ask ? html`${then ? html`<${Btn} onClick=${() => over(then)}>${then.title}<//>` : null}
                <${Btn} kind="primary" onClick=${() => over()}>Done<//>`
            : next && !ok && !ask ? html`<${Btn} kind=${v.nextEnds ? "" : "primary"} onClick=${() => {
                if (v.nextEnds) over(); else { runner.go(look(), Date.now()); draw((x) => x + 1); if (runner.over) over(); }
              }}>${typeof v.next === "string" ? v.next : "Next"}<//>` : null}
        </div>`}
    </div>
  </div>`;
}
