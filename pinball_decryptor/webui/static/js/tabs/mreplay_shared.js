// Pieces the Replay a machine game cards share: the Stern Emulate tab's
// (PAD-1786, emulate.js) and the Jersey Jack one's (PAD-1805, emulate_jjp.js).

import { html, useEffect, useRef, useState, cx, call, Button, Field, Note, Select } from "../core/ui.js";
import { Film, FilmSteps, FilmTrack } from "./mreplay_film.js";

export function clock(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// One side of the divergence check: a mode log, the line where it parts marked.
// With follow (PAD-1807, live): keep the newest line in view as the replay goes,
// unless the user scrolled up to read.
export function LogSide({ head, rows, mark, follow }) {
  const box = useRef(null);
  const n = (rows || []).length;
  useEffect(() => {
    const el = box.current;
    if (follow && el && el.dataset.held !== "1") el.scrollTop = el.scrollHeight;
  }, [n, follow]);
  const onScroll = (e) => {
    const el = e.currentTarget;
    el.dataset.held = el.scrollHeight - el.scrollTop - el.clientHeight > 24 ? "1" : "";
  };
  return html`<div class="stack mr-log">
    <span class="small muted">${head}</span>
    <div class="mr-lines mono small" ref=${box} onScroll=${follow ? onScroll : null}>
      ${(rows || []).map(([t, text], i) => html`<div class=${cx("mr-line", i === mark && "mr-part")}>
        <span class="dim">${(t / 1000).toFixed(1)}</span> ${text}</div>`)}
      ${(rows || []).length ? null : html`<div class="muted">Nothing logged.</div>`}
    </div>
  </div>`;
}

function seconds(text) {
  const m = /^\s*(?:(?:(\d+):)?(\d+):)?(\d+(?:\.\d+)?)\s*$/.exec(String(text || ""));
  return m ? Number(m[1] || 0) * 3600 + Number(m[2] || 0) * 60 + Number(m[3]) : null;
}

// Save a video (PAD-2469, webui/emulate_clip.py): the best ball, the whole game, one ball or a part of the
// picked game as one .mp4. ready: the card has all a replay needs; busy: a replay is on.
export function ClipPart({ c, ns, ready, busy }) {
  const cuts = c.cuts || [];
  const [pick, setPick] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const key = pick === "part" || cuts.some((x) => x.key === pick) ? pick : (cuts[0] || {}).key || "part";
  const cut = cuts.find((x) => x.key === key);
  const a = cut ? cut.at : seconds(from), b = cut ? cut.at + cut.secs : seconds(to);
  const good = a !== null && b !== null && b > a;
  const mins = good ? Math.max(1, Math.round((c.boot + a / c.lead + (b - a) * c.pace) / 60)) : 0;
  const working = c.state === "replay" || c.state === "draw";
  const options = cuts.map((x) => ({ value: x.key, label: x.label })).concat([{ value: "part", label: "Part of the game" }]);
  return html`<div class="stack mr-clip">
    <strong>Save a video</strong>
    <span class="small muted">Plays the game again out of sight and saves it as a video, with the game's screen, its playfield lights, the score and the sound.</span>
    <div class="row wrap">
      <${Select} sm value=${key} options=${options} disabled=${working} onChange=${setPick} />
      ${cut ? null : html`<span class="small">From</span>
        <${Field} sm width="64px" value=${from} placeholder="m:ss" disabled=${working} onChange=${setFrom} />
        <span class="small">to</span>
        <${Field} sm width="64px" value=${to} placeholder=${clock(c.length)} disabled=${working} onChange=${setTo} />`}
      ${working ? html`<${Button} size="sm" onClick=${() => call(`${ns}.mreplay_clip_stop`)}
          title="Stops without saving a video.">Stop<//>`
        : html`<${Button} size="sm" kind="primary" icon="video" disabled=${!ready || busy || !good}
          onClick=${() => call(`${ns}.mreplay_clip`, key, from, to)}>Save a video…<//>`}
      ${good && !working ? html`<span class="small muted">Takes about ${mins} minute${mins === 1 ? "" : "s"}.</span>` : null}
    </div>
    <${Film} c=${c} />
    <${FilmTrack} c=${c} part=${good ? [a * 1000, b * 1000] : null} />
    ${working ? html`<${FilmSteps} c=${c} />` : null}
    ${working && c.again ? html`<${Note}>This computer could not keep up, so the game is being filmed again at normal speed.<//>` : null}
    ${c.line ? html`<${Note} kind=${c.state === "failed" ? "warn" : c.state === "done" ? "ok" : ""}>${c.line}<//>` : null}
    ${c.state === "done" && c.warn ? html`<${Note} kind="warn">${c.warn}<//>` : null}
    ${c.state === "done" ? html`<div class="row">
      <${Button} size="sm" kind="primary" icon="play" onClick=${() => call(`${ns}.mreplay_clip_open`)}>Open video<//>
      <${Button} size="sm" onClick=${() => call(`${ns}.mreplay_clip_folder`)}>Show in folder<//>
    </div>` : null}
  </div>`;
}

/** The replay's speed for its status line: " · 2x" (one decimal while it is on its way from one speed to another). */
export const speedText = (run) => run.speed ? ` · ${Math.round(run.speed * 10) / 10}x` : "";

/** The speeds, Pause and Jump to of a running replay (PAD-2376: every maker's card). go(rpc, ...args). */
export function RunControls({ r, go }) {
  const run = r.run;
  const [jump, setJump] = useState("");
  const off = run.state !== "running";
  return html`<div class="stack">
    <div class="row">
      ${(r.speeds || []).map((k) => html`<${Button} size="sm" kind=${run.speed === k ? "primary" : "ghost"}
        disabled=${off} onClick=${() => go("mreplay_speed", k)}>${k}x<//>`)}
      <${Button} size="sm" disabled=${off} onClick=${() => go("mreplay_pause")}>${run.paused ? "Resume" : "Pause"}<//>
    </div>
    <div class="row">
      <${Field} sm width="70px" value=${jump} placeholder="m:ss" onChange=${setJump} />
      <${Button} size="sm" disabled=${off || !jump}
        title="Runs fast to that time in the game, then goes on at the speed it had. A replay cannot go back."
        onClick=${() => {
          const p = String(jump).split(":").map(Number);
          const sec = p.length > 1 ? p[0] * 60 + p[1] : p[0];
          if (!Number.isNaN(sec)) go("mreplay_jump", sec);
        }}>Jump to<//>
    </div>
  </div>`;
}
