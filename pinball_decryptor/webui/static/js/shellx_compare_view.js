// Compare projects: what one row looks or sounds like in both projects (PAD-2478). Wipe lays Project A over Project B in one
// frame, cut at a line you drag; Side by side keeps them next to each other.
import { html, useEffect, useLayoutEffect, useRef, useState, Button, Seg, Spinner, cx, tip, mediaUrl } from "./core/ui.js";
import { call } from "./core/rpc.js";
import { WipeCover, WipeSwitch } from "./core/wipe.js";
import { WaveBand, openLevels, soundClock } from "./core/soundmeter.js";
import { follow } from "./core/follow.js";

const SIDES = ["Project A", "Project B"];
const clockOf = (t) => Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0");
const size = (s) => (s ? s[0] + " x " + s[1] : "");

function Transport({ playing, onPlay, pos, total, onSeek, title, children }) {
  return html`<div class="row sxc-transport">
    <${Button} icon=${playing ? "pause" : "play"} cls="sxc-play" label=${playing ? "Pause" : "Play"} title=${title} disabled=${!total} onClick=${onPlay} />
    <input type="range" min="0" max=${total || 1} step="0.01" value=${pos} disabled=${!total} aria-label="Where it plays"
      onInput=${(e) => onSeek(Number(e.currentTarget.value))} />
    <span class="mono small nw">${clockOf(pos)} / ${clockOf(total || 0)}</span>${children}</div>`;
}

// the two layers and the line. ghost: the row before is still on show while the next one loads
function Frame({ wipe, ghost, cls, over, children }) {
  return html`<div class=${cx("sxc-shot sxc-one", cls, ghost && "sxc-ghost")} style=${wipe.style}>
    <div class="sxc-lay">${children[1]}</div>
    <div class="sxc-lay wipe-before">${children[0]}</div>
    ${over || null}
    <${WipeCover} wipe=${wipe} left=${SIDES[0]} right=${SIDES[1]} />
    ${ghost ? html`<span class="sxc-late"><${Spinner} /></span>` : null}</div>`;
}

// Two pictures of any sizes, each as large as the frame lets it be; a small one is not blown up past four times.
function WipePictures({ src, alts, ...rest }) {
  const [big, setBig] = useState([0, 0]);
  const seen = (e) => { const { naturalWidth: w, naturalHeight: h } = e.currentTarget; setBig((b) => (w <= b[0] && h <= b[1] ? b : [Math.max(w, b[0]), Math.max(h, b[1])])); };
  useLayoutEffect(() => setBig([0, 0]), [src[0], src[1]]);
  const fit = big[0] ? `max-width:${big[0] * 4}px;max-height:${big[1] * 4}px` : "";
  return html`<${Frame} ...${rest}>${src.map((s, i) => html`<img key=${s} src=${s} alt=${alts[i]} style=${fit} onLoad=${seen} draggable=${false} />`)}<//>`;
}

function WipeClips({ got, alts, ghost, wipe }) {
  const els = [useRef(null), useRef(null)];
  const cued = useRef(true);           // before the first Play both show the same moment of the clip, not two posters
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [total, setTotal] = useState(0);
  const [failed, setFailed] = useState(false);
  const step = () => {
    const [a, b] = els.map((e) => e.current);
    if (!a || !b || cued.current) return;
    follow(a, b);
    setPos(b.currentTime);
  };
  const cue = () => {
    const [a, b] = els.map((e) => e.current);
    if (!a || !b || !a.duration || !b.duration) return;
    setTotal(b.duration);
    if (cued.current) a.currentTime = b.currentTime = Math.min(a.duration, b.duration) / 3;
  };
  useEffect(() => {
    if (!playing) { step(); return undefined; }
    let raf = requestAnimationFrame(function loop() { step(); raf = requestAnimationFrame(loop); });
    return () => cancelAnimationFrame(raf);
  }, [playing]);
  useEffect(() => { if (ghost) els.forEach((e) => e.current && e.current.pause()); }, [ghost]);
  useEffect(() => () => els.forEach((e) => e.current && e.current.pause()), []);
  const seek = (t) => { cued.current = false; els[1].current.currentTime = t; step(); };
  const play = () => {
    const b = els[1].current;
    if (!b.paused) { b.pause(); return; }
    if (cued.current || b.ended) seek(0);
    const p = b.play();
    if (p && p.catch) p.catch(() => {});
  };
  if (failed || !got.every((g) => g.plays)) return html`<${WipePictures} src=${got.map((g) => mediaUrl(g.poster))} alts=${alts} wipe=${wipe} ghost=${ghost} />`;
  return html`<${Frame} wipe=${wipe} ghost=${ghost}>${got.map((g, i) => html`<video key=${g.path} ref=${els[i]} preload="auto" playsinline muted=${i === 0}
        src=${mediaUrl(g.path)} aria-label=${alts[i]} onLoadedMetadata=${cue} onError=${() => got.every((x) => x.poster) && setFailed(true)}
        ...${i ? { onPlay: () => setPlaying(true), onPause: () => setPlaying(false), onSeeked: step } : {}}></video>`)}<//>
    <${Transport} playing=${playing} onPlay=${play} pos=${pos} total=${total} onSeek=${seek} title="Plays both together. You hear Project B." />`;
}

function WipeSounds({ got, levels, hear, setHear, ghost, wipe }) {
  const els = [useRef(null), useRef(null)];
  const frame = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const secs = levels.map((d) => d.seconds);
  const total = Math.max(...secs);
  const now = () => els[hear].current;
  const show = (t) => {
    setPos(t);
    const box = frame.current;
    if (!box) return;
    box.style.setProperty("--t", t / total);
    box.querySelectorAll(".sxc-wave").forEach((w) => w.style.setProperty("--at", Math.min(1, t / Number(w.dataset.secs))));
  };
  useEffect(() => {
    if (!playing) return undefined;
    const clock = soundClock(now());
    let raf = requestAnimationFrame(function loop() { show(Math.min(clock(secs[hear]), total)); raf = requestAnimationFrame(loop); });
    return () => cancelAnimationFrame(raf);
  }, [playing, hear]);
  const hush = () => els.forEach((e) => e.current && e.current.pause());
  useEffect(() => { if (ghost) hush(); }, [ghost]);
  useEffect(() => hush, []);
  const start = (el) => { const p = el.play(); if (p && p.catch) p.catch(() => setPlaying(false)); };
  const play = () => {
    const el = now();
    if (!el.paused) { el.pause(); return; }
    if (pos >= secs[hear] - 0.05) { el.currentTime = 0; show(0); } else el.currentTime = pos;
    start(el);
  };
  // the other project's sound goes on from the same moment
  const swap = (i) => {
    const t = playing ? now().currentTime : pos, was = playing;
    hush();
    setHear(i);
    if (was && t < secs[i]) { els[i].current.currentTime = t; start(els[i].current); } else setPlaying(false);
  };
  const seek = (t) => { now().currentTime = Math.min(t, secs[hear]); show(t); };
  const wave = (i) => html`<span class=${cx("sxc-wave", i ? "sxc-wave-b" : "sxc-wave-a")} data-secs=${secs[i]} style=${`width:${(100 * secs[i]) / total}%`}>
    <${WaveBand} data=${levels[i]} /></span>`;
  return html`<div class="sxc-hold" ref=${frame}>
      <${Frame} wipe=${wipe} ghost=${ghost} cls="sxc-waves" over=${html`<i class="sxc-head"></i>`}>${[wave(0), wave(1)]}<//></div>
    ${got.map((g, i) => html`<audio key=${g.path} ref=${els[i]} preload="auto" src=${mediaUrl(g.path)}
      ...${i === hear ? { onPlay: () => setPlaying(true), onPause: () => setPlaying(false) } : {}}></audio>`)}
    <${Transport} playing=${playing} onPlay=${play} pos=${pos} total=${total} onSeek=${seek} title=${"Plays the sound of " + SIDES[hear] + "."}>
      <span class="lbl nw">Hear</span><${Seg} value=${hear} onChange=${swap} options=${SIDES.map((w, i) => ({ value: i, label: w,
        title: "Plays the sound of " + w + ". Switching while it plays goes on from the same moment." }))} />
    <//>`;
}

// a side with nothing to show: not there, or there and not to be drawn
const has = (row, i) => !!(row.sides && row.sides[i]) || !!(i ? row.size_b : row.size_a);

function Beside({ kind, row, got, i }) {
  const g = got[i], w = SIDES[i], alt = row.name + ", " + w;
  if (!g) return html`<span class="muted">${has(row, i) ? "PAD can't show this one." : "Not in this project"}</span>`;
  if (kind === "picture") return html`<img src=${g} alt=${alt} />`;
  if (kind === "sound") return html`<audio controls preload="metadata" src=${mediaUrl(g.path)}></audio>`;
  if (g.plays) return html`<video controls preload="none" poster=${g.poster ? mediaUrl(g.poster) : undefined} src=${mediaUrl(g.path)}></video>`;
  return g.poster ? html`<img src=${mediaUrl(g.poster)} alt=${alt} />` : html`<span class="muted">${g.note || "No picture"}</span>`;
}

// kind: "picture" (a scene too), "video" or "sound". version changes when the lists do, so the row is read again.
export function Sides({ row, kind, sized, names, version, wipe, on, setOn, hear, setHear, intro }) {
  const [shown, setShown] = useState(null);       // {row, kind, got, levels}
  useEffect(() => {
    let live = true;
    // held for a moment, so an arrow key kept down draws only the row it stops on
    const t = setTimeout(async () => {
      const got = (await call(kind === "picture" ? "shellx.compare_pair" : "shellx.compare_media", row.id)) || [null, null];
      const levels = kind === "sound" && got[0] && got[1] ? ((await call("shellx.compare_levels", row.id)) || [null, null]).map(openLevels) : null;
      if (live) setShown({ row, kind, got, levels });
    }, 120);
    return () => { live = false; clearTimeout(t); };
  }, [row.k, kind, version]);
  // the row before stays, dimmed, until the next one is here
  const s = shown && shown.kind === kind ? shown : null;
  const ghost = !!s && s.row.k !== row.k;
  const got = s && s.got;
  const can = !got ? "" : [0, 1].some((i) => !got[i] && has(s.row, i)) ? "PAD can't show one of the two."
    : !got[0] || !got[1] ? "Only one project has this, so there is nothing to compare."
    : kind === "sound" && !(s.levels && s.levels[0] && s.levels[1]) ? "PAD can't draw one of these sounds."
    : kind === "video" && !got.every((g) => g.plays) && !got.every((g) => g.poster) ? "PAD can't show one of these videos." : "";
  const wiping = on && !can;
  const alts = SIDES.map((w) => (s ? s.row.name : row.name) + ", " + w);
  const about = (i) => html`<div key=${i}><b>${SIDES[i]}</b>${sized && size(i ? row.size_b : row.size_a) ? " (" + size(i ? row.size_b : row.size_a) + ")" : ""}
    <div class="small muted ellip" ...${tip(row.say ? "" : names[i])}>${row.say ? row.say[i] : names[i]}</div></div>`;
  const all = { got, alts, wipe, ghost };
  return html`<div class="row sxc-title"><div class="h3 ellip grow" title=${row.name}>${row.name}</div>
      <${WipeSwitch} on=${on} onChange=${setOn} why=${can} plainTip="Shows the two projects next to each other."
        wipeTip="Lays Project A over Project B. Drag the line to compare them." /></div>
    ${intro || null}
    ${wiping ? html`<div class="sxc-wipe" key="wipe">
        ${!s ? html`<div class="sxc-shot sxc-one"><span class="sxc-late"><${Spinner} /></span></div>`
          : kind === "picture" ? html`<${WipePictures} src=${got} ...${all} />`
          : kind === "video" ? html`<${WipeClips} key=${s.row.k} ...${all} />`
          : html`<${WipeSounds} key=${s.row.k} levels=${s.levels} hear=${hear} setHear=${setHear} ...${all} />`}
        <div class="sxc-about">${about(0)}${about(1)}</div></div>`
      : html`<div class="sxc-pair" key="pair">${SIDES.map((w, i) => html`<figure key=${w}>
          <div class=${cx("sxc-shot", kind === "sound" && "sxc-snd", ghost && "sxc-ghost")}>${s ? html`<${Beside} key=${s.row.k} kind=${kind} row=${s.row} got=${got} i=${i} />`
            : html`<span class="sxc-late"><${Spinner} /></span>`}</div>
          <figcaption>${about(i)}</figcaption></figure>`)}</div>`}`;
}

// a theme's video look, video or music mode: words, not pictures
export function Said({ say }) {
  return html`<div class="sxc-pair">${SIDES.map((w, i) => html`<div key=${w} class="sxc-say"><b>${w}</b>
    <div>${say[i]}</div></div>`)}</div>`;
}
