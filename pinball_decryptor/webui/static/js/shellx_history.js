// Project > Change history (PAD-2343): the states kept of the project (shellx.tm, shellx_timemachine.py), newest first by
// day, each with what changed up to it and the way back to it; the history's older lines, from before the first of them,
// stay below.  PAD-2477: above the list the same states as a timeline.  Dragging along it only looks.  Going back runs the
// playhead back to the point while the files are put back, in place of the job window.

import { html, useEffect, useLayoutEffect, useMemo, useRef, useState, Modal, Button, Select, Note, Progress, Spinner,
         cx, tip } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { still } from "./core/motion.js";
import { layout, nearest, dayStep, runMs, ease, bar, groupOf, shortDay, GROUPS } from "./core/daytrack.js";
import { useWin } from "./shellx_win.js";

const words = (p) => ((p.what || []).length ? p.what.join(", ") : "The project's own notes and settings");

function HistoryPoint({ p, busy }) {
  const [open, setOpen] = useState(false);
  const lines = p.lines || [];
  const shown = open ? lines : lines.slice(-6);
  const hidden = lines.length - shown.length + (p.more || 0);
  return html`<div class=${cx("sx-tm-row", p.now && "now", p.why_not && "off")} data-point=${p.id}>
    <div class="sx-tm-at mono">${p.at}</div>
    <div class="sx-tm-what">
      ${p.now ? html`<b>How the project is now</b>` : null}
      ${(p.marks || []).map((m) => html`<span class="sx-tm-mark">${m}</span>`)}
      <span class="sx-tm-kinds">${words(p)}</span>
      ${shown.map((l) => html`<div class="sx-tm-line">${l}</div>`)}
      ${hidden > 0 ? html`<button class="sx-link small" onClick=${() => setOpen(true)} disabled=${open}>${open ? `${hidden} more in the text file` : `${hidden} more`}</button>` : null}
      ${p.why_not ? html`<div class="small muted">${p.why_not}</div>` : null}
    </div>
    ${p.now ? null : html`<${Button} sm disabled=${busy || !!p.why_not} onClick=${() => call("shellx.tm_go", p.id)}>Go back to this point<//>`}
  </div>`;
}

// ------------------------------------------------------------ the timeline
const isBuilt = (p) => (p.marks || []).some((m) => /^Built /.test(m));

// *pts* oldest first.  *play* {to, job} runs the playhead back to a point and holds it one stop short until *went*
// ({job, ok}) says how it ended; then onPlayed(ok).
function HistoryTrack({ pts, sel, onSel, back, play, went, onPlayed, fresh }) {
  const box = useRef(null), head = useRef(null), bars = useRef(null);
  const [room, setRoom] = useState(0);
  const L = useMemo(() => layout(pts, room), [pts, room]);
  const at = Math.max(0, pts.findIndex((p) => p.id === sel));
  const m = useRef({ x: 0, i: -1, raf: 0 }).current;
  const live = useRef({});
  live.current = { L, pts, onSel, onPlayed };

  useLayoutEffect(() => {
    const el = box.current;
    const look = () => setRoom(el.clientWidth);
    look();
    const ro = new ResizeObserver(look);
    ro.observe(el);
    return () => { ro.disconnect(); cancelAnimationFrame(m.raf); clearTimeout(m.wait); };
  }, []);

  // The playhead to *x*, straight into the page: a drag is one write a frame, and the bars after it are what going back undoes.
  const put = (x, all) => {
    const { L: l } = live.current;
    m.x = x;
    head.current.style.transform = `translateX(${x}px)`;
    const i = nearest(l.xs, x), els = bars.current.children;
    if (i !== m.i || all) {
      const [a, b] = all || m.i < 0 ? [0, els.length - 1] : [Math.min(i, m.i), Math.max(i, m.i)];
      for (let k = a; k <= b; k++) if (els[k]) els[k].classList.toggle("undone", k > i);
      m.i = i;
    }
    const el = box.current, edge = Math.min(60, el.clientWidth / 4);
    if (el.scrollWidth > el.clientWidth) {
      if (x < el.scrollLeft + edge) el.scrollLeft = x - edge;
      else if (x > el.scrollLeft + el.clientWidth - edge) el.scrollLeft = x - el.clientWidth + edge;
    }
    return i;
  };
  const glide = (to, ms, then) => {
    cancelAnimationFrame(m.raf);
    const from = m.x;
    if (!ms || still() || from === to) { put(to); if (then) then(); return; }
    let t0 = 0;
    const step = (t) => {
      t0 = t0 || t;
      const f = Math.min(1, (t - t0) / ms);
      put(from + (to - from) * ease(f));
      if (f < 1) m.raf = requestAnimationFrame(step); else if (then) then();
    };
    m.raf = requestAnimationFrame(step);
  };

  // where it stands: the picked point, gone to from the list or with the keys; a new size or list puts it there at once
  const seen = useRef(null);
  useLayoutEffect(() => {
    if (!L.xs.length || !room) return;
    const same = seen.current === L;
    if (!same) put(m.i < 0 ? L.xs[at] : m.x, true);
    const first = !seen.current;
    seen.current = L;
    if (m.drag || play) return;
    if (first || (!same && !fresh)) { cancelAnimationFrame(m.raf); put(L.xs[at]); } else glide(L.xs[at], fresh && !same ? 520 : 200);
  }, [L, at, play]);

  // ---- going back plays
  useEffect(() => {
    if (!play) return undefined;
    m.drag = null;
    const to = pts.findIndex((p) => p.id === play.to), end = pts.length - 1;
    m.run = { to, end, held: false };
    const stop = Math.min(end, to + 1);
    glide(L.xs[end], 260, () => glide(L.xs[stop], runMs(end - stop), () => { m.run.held = true; land(); }));
    return () => { m.run = null; };
  }, [play]);
  const land = () => {
    const run = m.run, w = live.current.went, { L: l } = live.current;
    if (!run || !run.held || !w || run.over) return;
    run.over = true;
    const done = () => { m.wait = setTimeout(() => live.current.onPlayed(w.ok), still() ? 0 : 320); };
    if (w.ok) glide(l.xs[run.to], 260, done); else glide(l.xs[run.end], runMs(run.end - run.to), done);
  };
  live.current.went = play && went && went.job === play.job ? went : null;
  useEffect(land, [went, play]);

  // ---- the hand on it
  const xOf = (e) => {
    const r = box.current.getBoundingClientRect();
    return (e.clientX - r.left) * (box.current.offsetWidth / (r.width || 1)) + box.current.scrollLeft;
  };
  const follow = () => {
    const d = m.drag, { L: l, pts: ps, onSel: tell } = live.current;
    if (!d) return;
    // past an edge the track moves along under the hand
    const el = box.current, r = el.getBoundingClientRect();
    if (d.e.clientX < r.left + 24) el.scrollLeft -= 12; else if (d.e.clientX > r.right - 24) el.scrollLeft += 12;
    const want = Math.max(l.xs[0], Math.min(l.xs[l.xs.length - 1], xOf(d.e))), gap = want - m.x;
    if (Math.abs(gap) < 3 || still()) d.caught = true;                // pressed far from it: it comes over first
    const i = put(d.caught ? want : m.x + gap * 0.4);
    if (ps[i].id !== d.id) { d.id = ps[i].id; tell(d.id); }
    m.raf = requestAnimationFrame(follow);
  };
  const onDown = (e) => {
    if (e.button !== 0 || play || !L.xs.length) return;
    const r = box.current.getBoundingClientRect();
    if (e.clientY > r.top + box.current.clientHeight * (r.height / box.current.offsetHeight)) return;    // its scroll bar
    e.preventDefault();
    head.current.focus({ preventScroll: true });
    box.current.setPointerCapture(e.pointerId);
    cancelAnimationFrame(m.raf);
    m.drag = { e: { clientX: e.clientX }, caught: false, id: sel };
    follow();
  };
  const onMove = (e) => { if (m.drag) m.drag.e = { clientX: e.clientX }; };
  const onUp = (e) => {
    if (!m.drag) return;
    const { L: l, pts: ps } = live.current;
    const x = e.type === "pointercancel" ? m.x : Math.max(l.xs[0], Math.min(l.xs[l.xs.length - 1], xOf(e)));
    m.drag = null;
    const i = nearest(l.xs, x);
    onSel(ps[i].id);
    glide(l.xs[i], 160);
  };
  const onKey = (e) => {
    if (play) return;
    const to = { ArrowLeft: at - 1, ArrowDown: at - 1, ArrowRight: at + 1, ArrowUp: at + 1, PageDown: dayStep(L.days, at, -1),
      PageUp: dayStep(L.days, at, 1), Home: 0, End: pts.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onSel(pts[Math.max(0, Math.min(pts.length - 1, to))].id);
  };
  const onWheel = (e) => {
    const el = box.current;
    if (el.scrollWidth <= el.clientWidth) return;
    e.preventDefault();
    el.scrollLeft += e.deltaX || e.deltaY;
  };

  const backAt = pts.findIndex((p) => p.id === back), x0 = L.xs[backAt], x1 = L.xs[pts.length - 1];
  const drawn = useMemo(() => pts.map((p, i) => html`<div key=${p.id} style=${`left:${L.xs[i]}px`}
      class=${cx("sx-tk-pt", p.why_not && "off", p.now && "now", fresh && p.now && "fresh")}>
      <div class="sx-tk-bar">${isBuilt(p) ? html`<i class="sx-tk-flag"></i>` : null}${bar(p.kinds).reverse().map((s) =>
        html`<i class=${"k-" + s.group} style=${`height:${s.h}px`}></i>`)}</div><i class="sx-tk-dot"></i></div>`), [pts, L, fresh]);
  const p = pts[at];
  return html`<div class=${cx("sx-tk", play && "playing")}>
    <div class="sx-tk-box" ref=${box} onPointerDown=${onDown} onPointerMove=${onMove} onPointerUp=${onUp}
      onPointerCancel=${onUp} onWheel=${onWheel}>
      <div class="sx-tk-in" style=${`width:${L.width}px`}>
        ${L.days.map((d) => html`<div class="sx-tk-day" key=${d.day} style=${`left:${d.x}px;width:${d.w}px`}><span>${shortDay(d.day)}</span></div>`)}
        <div ref=${bars}>${drawn}</div>
        ${backAt >= 0 && !play ? html`<svg class=${cx("sx-tk-arc", fresh && "fresh")} width=${L.width} height="30" aria-hidden="true">
          <path pathLength="1" d=${`M${x0},28 C${x0},4 ${x0 + 14},4 ${Math.min(x0 + 28, (x0 + x1) / 2)},4 L${Math.max(x1 - 28, (x0 + x1) / 2)},4 C${x1 - 14},4 ${x1},4 ${x1},28`} /></svg>` : null}
        <div class="sx-tk-head" ref=${head} role="slider" tabindex="0" aria-label="Point in the project's history"
          aria-valuemin="1" aria-valuemax=${pts.length} aria-valuenow=${at + 1} aria-disabled=${play ? "true" : null}
          aria-valuetext=${p ? `${p.day}, ${p.at}: ${words(p)}` : null} onKeyDown=${onKey}><i></i></div>
      </div>
    </div>
  </div>`;
}

// What the playhead stands on, and the way back to it; the going back itself while it runs.
function HistoryHere({ p, back, busy, job }) {
  if (job) {
    return html`<div class="sx-tk-here" role="status">
      <div class="grow"><b>${job.text}</b><${Progress} pct=${Math.round((job.frac || 0) * 100)} />
        <div class="small muted ellip">${job.cancelling ? "Canceling…" : job.detail || " "}</div></div>
      <${Button} disabled=${job.cancelling || !job.id} onClick=${() => call("shellx.job_cancel", job.id)}>Cancel<//>
    </div>`;
  }
  const kinds = p.kinds || [], lines = p.lines || [], away = p.away || [];
  return html`<div class="sx-tk-here">
    <div class="grow">
      <div class="sx-tk-when"><b>${p.day}</b> <span class="mono">${p.at}</span>
        ${p.now ? html`<span class="sx-tm-mark">Now</span>` : null}
        ${(p.marks || []).map((w) => html`<span class="sx-tm-mark">${w}</span>`)}</div>
      <div class="sx-tk-kinds">${kinds.length ? kinds.map(([k], i) => html`<span><i class=${"sx-tk-sw k-" + groupOf(k)}></i>${p.what[i]}</span>`)
        : html`<span>${words(p)}</span>`}</div>
      <div class="small muted ellip">${lines.length ? lines[lines.length - 1] : " "}</div>
      <div class="small sx-tk-away">${p.why_not ? p.why_not : p.now ? "This is how the project is now."
        : p.id === back || !away.length ? "The project is the same now as it was here." : html`<span>Going back here changes:</span>${away.map((w) => html`<span>${w}</span>`)}`}</div>
    </div>
    ${p.now ? null : html`<${Button} kind="primary" disabled=${busy || !!p.why_not} onClick=${() => call("shellx.tm_go", p.id)}>Go back to this point<//>`}
  </div>`;
}

function HistoryDialog({ close, path }) {
  const sx = useNs("shellx") || {};
  const shell = useNs("shell") || {};
  const tm = sx.tm, job = sx.job;
  const [uid, onClose] = useWin(close);
  useEffect(() => { call("shellx.tm_open"); return () => { call("shellx.tm_close"); }; }, []);

  // while the playhead runs back, the list stays as it was when it started
  const [play, setPlay] = useState(null);
  const sent = (tm && tm.points) || [];
  const going = job && job.step === "go" ? job : null;
  if (going && !(play && play.job === going.id) && sent.some((p) => p.id === going.point)) {
    setPlay({ to: going.point, job: going.id, text: going.text, pts: sent });
  }
  const pts = play ? play.pts : sent;
  const now = pts.find((p) => p.now) || pts[0];
  const [picked, setPicked] = useState("");
  const [fresh, setFresh] = useState("");             // the "now" a going back left behind: the new one comes in with a move
  const isFresh = !!fresh && !!now && fresh !== now.id;
  const here = pts.find((p) => p.id === picked) || now;
  const onPlayed = (ok) => {
    setFresh(ok ? now.id : "");
    setPicked(ok ? play.to : "");
    setPlay(null);
  };
  useEffect(() => { if (isFresh) setPicked(""); }, [isFresh]);

  const old = (tm && tm.old_lines) || [];
  const busy = !tm || tm.busy || !!shell.running || !!job || !!play;
  const order = useMemo(() => pts.slice().reverse(), [pts]);

  // the list follows the playhead, inside its own box
  const list = useRef(null);
  useEffect(() => {
    const el = list.current;
    if (!el || !here || pts.length < 2) return;
    const was = el.querySelector(".sx-tm-row.here"), row = el.querySelector(`[data-point="${CSS.escape(here.id)}"]`);
    if (was && was !== row) was.classList.remove("here");
    if (!row) return;
    row.classList.add("here");
    const a = row.getBoundingClientRect(), b = el.getBoundingClientRect(), z = el.offsetHeight / (b.height || 1);
    const over = (a.top - b.top) * z - 34, under = (a.bottom - b.bottom) * z + 2;
    if (over < 0) el.scrollTop += over; else if (under > 0) el.scrollTop += Math.min(under, over);
  });
  const onRow = (e) => {
    const row = !play && !e.target.closest("button") && e.target.closest(".sx-tm-row");
    if (row) setPicked(row.dataset.point);
  };
  const rows = useMemo(() => {
    const days = [];
    pts.forEach((p) => {
      if (!days.length || days[days.length - 1].day !== p.day) days.push({ day: p.day, rows: [] });
      days[days.length - 1].rows.push(p);
    });
    return html`${days.map((d) => html`<div class="sx-tm-day" key=${d.day}><div class="sx-tm-dayname">${d.day}</div>
        ${d.rows.map((p) => html`<${HistoryPoint} key=${p.id} p=${p} busy=${busy} />`)}</div>`)}
      ${old.length ? html`<div class="sx-tm-day"><div class="sx-tm-dayname">Before the first state kept</div>
        <pre class="sx-logview mono">${old.slice().reverse().join("\n")}</pre></div>` : null}`;
  }, [pts, busy, tm && tm.old_lines]);

  const limits = [...((tm && tm.limits) || []).map((n) => ({ value: String(n), label: `${n} GB` })), { value: "0", label: "Off" }];
  const track = pts.length > 1;
  const used = new Set(pts.flatMap((p) => (p.kinds || []).map(([k]) => groupOf(k))));
  const shownJob = track && (job && job.point ? job : play ? { text: play.text, frac: 1, detail: "" } : null);
  return html`<${Modal} title="Change history" icon="list" xwide onClose=${going || play ? null : onClose} cls=${uid}
    footer=${html`<${Button} icon="external" disabled=${!tm || !tm.log} onClick=${() => call("shellx.open_in_viewer", path)}>Open in text viewer<//>
      <${Button} kind="primary" disabled=${!!(going || play)} onClick=${close}>Close<//>`}>
    <div class="sx-tm-top">
      <div class="small muted grow">PAD keeps how the project was as you work. Going back changes the whole project, and how it is now is kept too, so you can return.</div>
      ${tm && tm.limits ? html`<label class="sx-tm-limit small" ...${tip("The most the kept states may take on this disk. When it is full, the oldest go first.")}>
        <span>${tm.size} kept, at most</span>
        <${Select} sm value=${String(tm.limit)} options=${limits} disabled=${busy} width=${84}
          onChange=${(v) => call("shellx.tm_limit", Number(v))} /></label>` : null}
    </div>
    ${tm && tm.note ? html`<${Note} kind="err">${tm.note}<//>` : null}
    ${tm && tm.limits && !tm.limit ? html`<${Note}>No earlier states are kept for this project. Pick a size above to keep them from now on.<//>` : null}
    ${track ? html`<div class="sx-tk-wrap">
      <div class="sx-tk-legend small"><span class="grow muted">Drag along the timeline to see what changed. Nothing changes until you go back.</span>
        ${GROUPS.filter(([g]) => used.has(g)).map(([g, name]) => html`<span><i class=${"sx-tk-sw k-" + g}></i>${name}</span>`)}
        ${pts.some(isBuilt) ? html`<span><i class="sx-tk-flag"></i>Card built</span>` : null}</div>
      <${HistoryTrack} pts=${order} sel=${here.id} onSel=${setPicked} back=${!play && tm && tm.back} play=${play}
        went=${tm && tm.went} onPlayed=${onPlayed} fresh=${isFresh} />
      <${HistoryHere} p=${here} back=${tm && tm.back} busy=${busy} job=${shownJob} /></div>` : null}
    ${!tm || (tm.busy && !pts.length) ? html`<div class="row"><${Spinner} /><span class="muted">Loading…</span></div>`
      : html`<div class=${cx("sx-tm-list", track && "tracked")} ref=${list} onClick=${track ? onRow : null}>${rows}</div>`}
  <//>`;
}
registerDialog("project_history", HistoryDialog);
