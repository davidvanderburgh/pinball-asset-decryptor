// Retheme map > Share reel (service ns "shellx", key "reel"; webui/shellx_reel.py): a short video of the retheme.
// PAD-2724: it comes together on a strip of film. Choosing fills the strip, a clip dragged off it is left out, and a
// playhead runs along it while the video is drawn.
import { html, useEffect, useRef, useState, Button, Field, Note, Progress, Spinner, cx, mediaUrl, tip } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { headAt, isOut, spans } from "./core/filmcut.js";
import { loadCss } from "./core/loadcss.js";
import { still } from "./core/motion.js";
import { FloatWin, useSingleton } from "./shellx_dialogs.js";

const CARD_TIP = "The game's official card image. Its own clips play beside yours, marked Original.";
const PLAIN = { title: "Title", callout: "Callout", end: "End" };
const EACH_MS = 90;                // between two clips that come onto the strip together
const LIFT = 4;                    // px the pointer moves before a press is a drag
const GONE_MS = 260;               // a clip that was let go fades, then its place closes

const long = (s) => `${s.toFixed(1)} s`;
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

// *parts*: what the video shows, in order. *full*: the seconds the whole strip is long. *take(key)*: leave a clip out (a
// promise of whether it was). *head*: seconds into the video, or null for no playhead.
export function ReelStrip({ parts, full, take, head }) {
  const box = useRef(null), lift = useRef(null), comes = useRef(new Map());     // comes: key -> its delay, kept as long as it is shown
  const [wide, setWide] = useState(0);
  const [drag, setDrag] = useState(null);         // {key, x, y, w, h, out}: the piece in the hand, a copy over the page
  useEffect(() => {
    const el = box.current, fit = () => setWide(el.clientWidth);
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const total = parts.reduce((n, p) => n + p.seconds, 0), places = spans(parts, wide / Math.max(full, total, 1));
  const clips = parts.filter((p) => p.kind === "clip").length;
  let fresh = 0;
  comes.current = new Map(parts.map((p) => [p.key, comes.current.has(p.key) ? comes.current.get(p.key) : EACH_MS * fresh++]));

  // Leaves the clip *p* out, and gives the keyboard the one that takes its place
  const leave = async (p) => {
    const at = parts.indexOf(p), next = [...parts.slice(at + 1), ...parts.slice(0, at).reverse()].find((q) => q.kind === "clip");
    const keyed = box.current.contains(document.activeElement);
    if (!(await take(p.key)) || !keyed || !next) return;
    const el = [...box.current.querySelectorAll(".sxr-tile")].find((e) => e.dataset.key === next.key);
    if (el) el.focus();
  };
  const press = (e, p) => {
    if (e.button !== 0 || drag) return;
    const el = e.currentTarget, r = el.getBoundingClientRect(), k = el.offsetWidth / (r.width || 1);   // CSS px per px of the screen (zoom)
    const x0 = e.clientX, y0 = e.clientY, base = { key: p.key, w: r.width * k, h: r.height * k };
    let now = null;
    const move = (ev) => {
      const dx = ev.clientX - x0, dy = ev.clientY - y0;
      if (!now && Math.hypot(dx, dy) < LIFT) return;
      now = { ...base, x: (r.left + dx) * k, y: (r.top + dy) * k, out: isOut(dy, r.height) };
      setDrag(now);
    };
    const end = async (out) => {
      for (const [n, f] of on) window.removeEventListener(n, f, true);
      if (!now) return;
      const film = lift.current, slow = still() ? 0 : GONE_MS;
      if (film && slow) {
        const to = out ? { transform: "translateY(26px) scale(.8)", opacity: 0 }
          : { transform: `translate(${r.left * k - now.x}px,${r.top * k - now.y}px)` };
        film.animate([{ transform: "none", opacity: 1 }, to], { duration: slow, easing: "cubic-bezier(.2,.75,.25,1)", fill: "forwards" });
        await wait(slow);
      }
      if (out) await leave(p);
      setDrag(null);
    };
    const key = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(false); } };
    const on = [["pointermove", move], ["pointerup", () => end(!!now && now.out)], ["pointercancel", () => end(false)], ["keydown", key]];
    for (const [n, f] of on) window.addEventListener(n, f, true);
  };
  const face = (p) => html`${p.kind !== "clip" ? html`<span>${PLAIN[p.kind]}</span>` : p.pic ? html`<img src=${mediaUrl(p.pic)} alt="" draggable=${false} />` : null}
    <span class="len">${long(p.seconds)}</span>`;
  const held = drag && parts.find((p) => p.key === drag.key);
  return html`<div class="sxr-scroll"><div class="fc-strip" ref=${box}><div class="fc-tiles sxr-tiles" role="list">
      ${parts.map((p, i) => {
        const grab = !!take && p.kind === "clip" && clips > 1;
        const name = p.kind === "clip" ? p.name : p.kind === "callout" && p.name ? `Callout: ${p.name}` : PLAIN[p.kind];
        return html`<div key=${p.key} data-key=${p.key} role="listitem" aria-label=${`${name}, ${long(p.seconds)}`} tabindex=${grab ? 0 : undefined}
          class=${cx("sxr-tile", p.kind !== "clip" && "plain", grab && "take", held === p && "lifted")}
          style=${`width:${places[i].w}px;transform:translateX(${places[i].x}px)`}
          onPointerDown=${grab ? (e) => press(e, p) : undefined}
          onKeyDown=${grab ? (e) => { if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); leave(p); } } : undefined}
          ...${tip(name)}><div class="fc-tile" style=${`animation-delay:${comes.current.get(p.key)}ms`}>${face(p)}</div></div>`;
      })}
      ${head == null || still() ? null : html`<i class="sxr-head" style=${`transform:translateX(${headAt(parts, places, head)}px)`}></i>`}
    </div></div></div>
    ${held ? html`<div class=${cx("sxr-lift", drag.out && "out")} ref=${lift} style=${`left:${drag.x}px;top:${drag.y}px;width:${drag.w}px;height:${drag.h}px`}>
      <div class="fc-tile">${face(held)}</div>${drag.out ? html`<b>Let go to leave it out</b>` : null}</div>` : null}`;
}

function ReelDialog({ close }) {
  const dup = useSingleton("share_reel", close);
  const sx = useNs("shellx");
  const [title, setTitle] = useState(null);
  const [card, setCard] = useState(null);
  const st = sx.reel;
  useEffect(() => {
    if (dup) return undefined;
    loadCss("/static/css/tabs/filmstrip.css");
    call("shellx.reel_open").then((r) => { if (!r) close(); });
    return () => { call("shellx.reel_close"); };
  }, []);
  if (dup || !st) return null;
  const sendCard = (t) => { setCard(null); call("shellx.reel_card", t); };
  const job = sx.job && sx.job.reel ? sx.job : null, working = st.step === "choose" || st.step === "draw", ready = st.step === "ready";
  const name = title == null ? st.title : title, out = st.out.length;
  const parts = st.strip.filter((p) => !st.out.includes(p.key)), seconds = parts.reduce((n, p) => n + p.seconds, 0);
  const clips = parts.filter((p) => p.kind === "clip").length;
  return html`${working ? html`<div class="sxr-shield"></div>` : null}<${FloatWin} title="Share reel" icon="video" onClose=${close} cls="sx-reel"
    footer=${html`<span class="grow"></span>
      ${ready || st.step === "draw" ? html`<${Button} kind="primary" disabled=${!!sx.job || !ready} onClick=${() => call("shellx.reel_make", name)}>Make video…<//>`
        : html`<${Button} kind="primary" disabled=${!!sx.job || st.finding || working} onClick=${() => call("shellx.reel_choose", name)}>Choose clips<//>`}
      <${Button} onClick=${close}>Close<//>`}>
    <p class="muted sxr-intro">Makes a video of about a minute from this project: your clips beside the originals, your callouts and your music.</p>
    <div class="sxr-form">
      <span class="lbl nw" ...${tip("Shown at the start and the end of the video.")}>Title</span>
      <${Field} value=${name} onChange=${setTitle} disabled=${working} />
      ${st.cards || st.finding ? html`<span class="lbl nw" ...${tip(CARD_TIP)}>Original clips from</span>
        ${st.finding ? html`<span class="row muted small sxr-find"><${Spinner} /> Looking for the game's card image…</span>`
          : html`<span class="row sxr-card"><${Field} value=${card == null ? st.card : card} onChange=${setCard} onCommit=${sendCard} disabled=${working} mono placeholder="Card image (.raw)" />
            <${Button} disabled=${working} onClick=${() => { setCard(null); call("shellx.reel_browse"); }}>Browse…<//></span>`}` : null}
    </div>
    ${st.cards && !st.finding && !st.card ? html`<${Note}>Without the official card image, a clip whose original is not on this PC plays alone.<//>` : null}
    <${ReelStrip} parts=${parts} full=${st.full} take=${ready ? (key) => call("shellx.reel_leave_out", key) : null}
      head=${st.step === "draw" && job ? job.frac * seconds : null} />
    <div class="sxr-under small muted">
      ${working && job ? html`<span class="what">${job.cancelling ? "Canceling…" : job.detail || job.text}</span><${Progress} pct=${Math.round((job.frac || 0) * 100)} />
          <${Button} size="sm" disabled=${job.cancelling} onClick=${() => call("shellx.job_cancel", job.id)}>Cancel<//>`
        : ready ? html`<span class="grow">${clips > 1 ? "Drag a clip off the strip to leave it out, or select it and press Delete." : "A reel needs at least one clip."}</span>
          ${out ? html`<span>${out === 1 ? "1 clip left out." : `${out} clips left out.`}</span><${Button} size="sm" onClick=${() => call("shellx.reel_put_back")}>Put back<//>` : null}
          <span>${`${Math.round(seconds)} seconds`}</span>`
          : html`<span>Press Choose clips to see what the video will show.</span>`}
    </div>
  <//>`;
}

registerDialog("share_reel", ReelDialog);
