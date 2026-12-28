// PAD-2602 Record a clip: film with a webcam, or record the screen, for one slot. Python (webui/video_record.py) films
// and then opens "Use part of a clip" on what it filmed; this draws the live picture, the countdown and the buttons. It
// is open while the video tab's "record" key (v) is set, so Python opens and closes it.

import { html, useEffect, useState, Button, Modal, Note, Seg, Select, Spinner, call, cx } from "../core/ui.js";
import { kOf, largest } from "../core/cropbox.js";
import { showTime } from "../core/songtime.js";

export const RECORD_TIP = "Films a clip with your webcam, or records the screen, to use in this slot. The recording stays on this computer.";

const T = {
  mic: "Records sound with the clip.",
  again: "Looks for cameras once more.",
  start: "Counts down from 3, then records.",
  stop: "Ends the recording and opens it, so you can pick the part to use.",
  back: "Goes back without recording.",
};
const KINDS = [{ value: "camera", label: "Webcam" }, { value: "screen", label: "Screen" }];
const NO_SOUND = "none";                // no microphone is called this: Python lists them as the system names them

// how long it has been recording
function Clock({ longest }) {
  const [t, setT] = useState(0);
  useEffect(() => {
    const from = performance.now();
    const job = setInterval(() => setT(Math.min(longest, (performance.now() - from) / 1000)), 100);
    return () => clearInterval(job);
  }, []);
  return html`<div class="vr-clock"><i></i><span class="mono">${`${Math.floor(t / 60)}:${String(Math.floor(t) % 60).padStart(2, "0")}`}</span></div>`;
}

function Live({ v, on, busy }) {
  const [size, setSize] = useState(null);
  const token = encodeURIComponent(new URLSearchParams(location.search).get("t") || "");
  const camera = v.kind === "camera", k = size && v.sw && v.sh ? kOf(size[0], size[1], v.sw, v.sh) : 1;
  const box = largest(k), cut = size && Math.abs(k - 1) > 0.02;
  const see = (e) => { const { naturalWidth: w, naturalHeight: h } = e.currentTarget; if (w && h) setSize([w, h]); };
  return html`<div class=${cx("vr-pic", on && "on")} style=${`aspect-ratio:${size ? `${size[0]}/${size[1]}` : "16/9"};width:min(100%, calc(52vh * ${size ? size[0] / size[1] : 16 / 9}))`}>
    ${on ? html`<img key=${`${v.kind} ${v[v.kind]}`} class=${camera ? "vr-mirror" : ""} alt=${camera ? "What the webcam sees" : "What is on the screen"}
      src=${`/camera?t=${token}&v=${v.id}-${encodeURIComponent(`${v.kind} ${v[v.kind]}`)}`} onLoad=${see} />` : null}
    ${on && cut ? html`<div class="vr-clip"><div class="vr-box" style=${`left:${box[0] * 100}%;top:${box[1] * 100}%;width:${box[2] * 100}%;height:${box[3] * 100}%`}></div></div>` : null}
    ${v.phase === "count" ? html`<div class="vr-count" key=${v.count} aria-live="assertive">${v.count}</div>` : null}
    ${v.phase === "rec" ? html`<${Clock} longest=${v.longest} />` : null}
    ${busy ? html`<div class="vr-wait"><${Spinner} /><span>${busy}</span></div>` : null}
  </div>`;
}

const BUSY = { look: "Looking for cameras…", ready: "Get ready…", save: "Saving the recording…" };

export function VideoRecordModal({ v }) {
  const camera = v.kind === "camera", list = camera ? v.cameras : v.screens, why = camera ? v.why_camera : v.why_screen;
  const taking = v.phase === "ready" || v.phase === "count" || v.phase === "rec", saving = v.phase === "save";
  const none = v.phase !== "look" && !list.length, locked = taking || saving || v.phase === "look";
  const [mic, setMic] = useState(null);                 // null: as Python has it
  const sound = mic != null ? mic : v.mic == null ? NO_SOUND : v.mic;
  const busy = v.phase === "open" ? (camera ? "Starting the camera…" : "Starting…") : BUSY[v.phase] || "";
  const close = () => call("video.record_close");
  const start = () => call("video.record_start", sound === NO_SOUND ? null : sound);
  const [w, h] = [v.sw, v.sh];
  return html`<${Modal} title=${`Record a clip: ${v.slot}`} icon="video" cls="vr-modal" xwide sticky onClose=${close}
    footer=${html`<span class="grow small muted">${v.stock ? `The original is ${showTime(v.stock)} long. ` : ""}${`A recording can be up to ${Math.round(v.longest / 60)} minutes long.`}</span>
      <${Button} onClick=${close}>Cancel<//>
      ${taking ? html`<${Button} key=${v.phase === "rec" ? "stop" : "back"} kind="primary" icon="stop" title=${v.phase === "rec" ? T.stop : T.back} onClick=${() => call("video.record_stop")}>Stop<//>`
        : html`<${Button} key="go" kind="primary" icon=${none ? undefined : "video"} title=${none ? undefined : T.start} busy=${saving} disabled=${v.phase !== "live"}
            onClick=${start}>${none ? (camera ? "No camera found" : "No screen to record") : "Record"}<//>`}`}>
    <div class="vs-body">
      <div class="row vs-line">
        <${Seg} value=${v.kind} options=${KINDS} disabled=${locked} onChange=${(k) => call("video.record_source", k)} />
        ${list.length > 1 || (camera && list.length) ? html`<${Select} label=${camera ? "Webcam" : "Screen"} value=${v[v.kind]} disabled=${locked} width=${260}
          onChange=${(id) => call("video.record_source", v.kind, id)} options=${list.map((x) => ({ value: x.id, label: x.name }))} />` : null}
        ${camera ? html`<${Button} size="sm" kind="ghost" title=${T.again} disabled=${locked} onClick=${() => call("video.record_look")}>Look again<//>` : null}
        <span class="grow"></span>
        ${v.sound ? html`<span class="lbl nw">Microphone</span><${Select} title=${T.mic} label="Microphone" value=${sound} disabled=${locked} width=${240} onChange=${setMic}
          options=${[{ value: NO_SOUND, label: "No sound" }, { value: "", label: "The computer's own choice" }, ...v.mics.map((n) => ({ value: n, label: n }))]} />` : null}
      </div>
      ${none ? html`<div class="vr-none"><b>${camera ? "No camera found" : "The screen cannot be recorded"}</b><span>${why}</span></div>`
        : html`<${Live} v=${v} on=${v.phase === "live" || taking} busy=${busy} />`}
      ${v.error ? html`<${Note} kind="err">${v.error}<//>` : null}
      ${none ? null : html`<div class="small muted">${camera ? "" : "Press Record, switch to what you want to record, then come back and press Stop. "}${w && h
        ? `The outline is the slot's shape, ${w} × ${h}. ` : ""}Next you pick the part to use.</div>`}
    </div>
  <//>`;
}
