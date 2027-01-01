// "Make a sound" (PAD-2710): describe an effect or a piece of music, this PC makes three takes, the picked one becomes the
// replacement.  The rules live in webui/sound_maker_ui.py; this is the window.

import { html, useEffect, useRef, useState, Button, Field, Modal, Note, Seg, Spinner, tip, call, cx } from "../core/ui.js";
import { useLevels } from "../core/soundmeter.js";
import { SplitPart } from "./audio.js";

const T = {
  go: "Makes three sounds from your description. You can also press Ctrl+Enter.",
  stop: "Stops. The takes that are already done stay here.",
  close: "Closes this window. The work carries on. Its icon in the status bar shows how far it is, and opens this window again.",
  use: "Makes this take the replacement for the sound and saves it in your project's Made sounds folder.",
  play: "Plays this take.",
  seconds: "Sets how long the sound is, from 0.5 to 120 seconds. It starts at the length of the game's own sound.",
  license: "Opens the license of Stable Audio in your browser.",
};
const KINDS = [{ value: "effect", label: "Effect" }, { value: "music", label: "Music" }];
const HINT = {
  effect: "For example: a heavy coin dropping into a metal slot, short echo",
  music: "For example: slow spooky organ music with deep drums, haunted house, 90 BPM",
};

function Take({ t, n, onUse }) {
  const levels = useLevels("audio.levels", t.path, 1);
  return html`<${SplitPart} path=${t.path} kind="vocals" label=${`Take ${n}`} what=${t.text} levels=${levels}
    onUse=${onUse} playTip=${T.play} useTip=${T.use} />`;
}

// what the window says about the time, rounded up
function needs(d, seconds) {
  const s = d.at + d.each * seconds;
  return s <= 50 ? "Three takes of this length need less than a minute on this PC."
    : `Three takes of this length need about ${Math.ceil(s / 60)} min on this PC.`;
}

export function MakeSound({ d }) {
  const [text, setText] = useState(d.text || "");
  const [kind, setKind] = useState(d.kind);
  const [secs, setSecs] = useState(String(d.seconds));
  const box = useRef(null), list = useRef(null);
  const takes = d.takes || [], work = d.state === "work";
  const n = Number(String(secs).replace(",", ".")), ok = n >= d.least && n <= d.most;
  const size = d.size[kind];
  useEffect(() => { if (box.current && !work) box.current.focus(); }, []);
  useEffect(() => {
    const el = work && list.current && list.current.lastElementChild;
    if (el) el.scrollIntoView({ block: "nearest" });
  }, [work, takes.length]);
  const go = () => { if (text.trim() && ok && !work && !d.blocked) call("audio.ms_start", text, kind, n); };
  const label = size ? `Download ${size} and make ${d.count} takes` : takes.length ? `Make ${d.count} more` : `Make ${d.count} takes`;
  const foot = html`${work ? html`<${Button} kind="ghost" icon="stop" title=${T.stop} disabled=${d.stopping}
      onClick=${() => call("audio.ms_cancel")}>${d.stopping ? "Stopping…" : "Stop"}<//>` : null}
    <span class="grow"></span>
    <${Button} title=${work ? T.close : undefined} onClick=${() => call("audio.ms_close")}>Close<//>
    ${work || d.blocked ? null : html`<${Button} kind="primary" cls="mksnd-go" title=${T.go} disabled=${!text.trim() || !ok} onClick=${go}>${label}<//>`}`;
  return html`<${Modal} dock="mksnd" title="Make a sound" icon="audio" wide onClose=${() => call("audio.ms_close")} footer=${foot}>
    <div class="stack mksnd" style="gap:12px">
      <div class="row" style="gap:10px"><span class="mono ellip" ...${tip(d.name)}>${d.name}</span>
        ${d.own ? html`<span class="muted small nw">${`${d.own} s`}</span>` : null}</div>
      <textarea ref=${box} class="area" rows="3" maxlength="400" value=${text} disabled=${work || d.blocked}
        aria-label="What the sound is" placeholder=${HINT[kind]}
        onInput=${(e) => setText(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } }}></textarea>
      <div class="row wrap" style="gap:10px 16px">
        <${Seg} value=${kind} options=${KINDS} onChange=${setKind} disabled=${work || d.blocked} />
        <label class="row" style="gap:8px"><span class="nw">Length</span>
          <${Field} sm type="number" width="84px" min=${d.least} max=${d.most} step="0.5" value=${secs} delay=${0} title=${T.seconds}
            disabled=${work || d.blocked} bad=${!ok} onChange=${setSecs} /><span class="muted">seconds</span></label>
      </div>
      ${d.state === "error" ? html`<${Note} kind="err">${d.error}<//>` : null}
      ${!work && !d.blocked ? html`<p class="mksnd-p">${!ok ? `The length can be ${d.least} to ${d.most} seconds.`
        : needs(d, n)}${!size ? "" : kind === "music" ? ` The first piece of music also downloads its part once (${size}).`
        : ` The first effect also downloads its part once (${size}).`}</p>` : null}
      ${!takes.length && !work && !d.blocked ? html`<p class="mksnd-p muted">Say what makes the sound and what it is like. English works best. It is good at effects and instrumental music. It cannot speak or sing words. The game's own loudness is matched when you build.</p>
        <p class="mksnd-p muted">The processor does the work, and nothing is uploaded. It needs about 2 GB of free memory.</p>` : null}
      ${work ? html`<div class="stack" style="gap:6px"><div class=${cx("pbar", d.pct ? "live" : "busy")} role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${d.pct}>
          <i style=${d.pct ? `width:${d.pct}%` : ""}></i></div>
        <div class="row small muted"><span>${d.stopping ? "Stopping…" : d.said}</span><span class="grow"></span><span>${d.stopping ? "" : d.left}</span></div></div>` : null}
      ${takes.length || d.coming ? html`<div class="stack mksnd-takes" ref=${list}>
        ${takes.map((t, i) => html`<${Take} key=${t.path} t=${t} n=${i + 1} onUse=${() => call("audio.ms_use", i)} />`)}
        ${Array.from({ length: d.coming || 0 }, (_x, i) => html`<div key=${"c" + i} class="mksnd-wait">${i === 0 && d.pct ? html`<${Spinner} />` : null}
          <span class="muted">${`Take ${takes.length + i + 1}`}</span></div>`)}
      </div>` : null}
      <div class="row small muted" style="gap:8px"><b>Powered by Stability AI</b><span>Stable Audio 3 Small</span>
        <a href="#" ...${tip(T.license)} onClick=${(e) => { e.preventDefault(); call("audio.ms_license"); }}>License</a></div>
    </div>
  <//>`;
}
