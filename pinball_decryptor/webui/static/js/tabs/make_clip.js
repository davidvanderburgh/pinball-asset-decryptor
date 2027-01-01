// "Make a clip" (PAD-2719): words, or a picture and words, become a clip of 3 to 5 seconds on this PC; the one the user
// takes is the slot's replacement.  The rules live in webui/clip_maker_ui.py; this is the window.

import { html, useEffect, useRef, useState, Button, Check, Modal, Note, Seg, Spinner, tip, call, cx, mediaUrl, thumbUrl } from "../core/ui.js";
import { lengthNote } from "./clip_cut.js";

export const CLIP_TIP = "Makes a new clip of 3 to 5 seconds from your words, or from a picture and your words.";
const T = {
  go: "Makes one clip from your description. You can also press Ctrl+Enter.",
  stop: "Stops. The clips that are already done stay here.",
  close: "Closes this window. The work carries on. Its icon in the status bar shows how far it is, and opens this window again.",
  use: "Makes this clip the slot's replacement and saves it in your project's Moving pictures folder.",
  pick: "Picks a picture that the clip starts from. Your words say how it moves.",
  unpick: "Makes the clip from your words alone.",
  sound: "Puts the sound of the game's own clip on the new one. On by default.",
};

const secs = (n) => `${Math.round(n * 100) / 100} s`;

// one made clip, playing over and over
function Player({ c, i, ratio, proxyFormat }) {
  const fmt = proxyFormat(), direct = fmt === "mp4", src = direct ? c.path : c.proxy;
  useEffect(() => { if (!src && !c.proxy_busy && !c.proxy_err) call("video.mc_proxy", i, fmt); }, [src, c.proxy_busy, c.proxy_err]);
  return html`<div class="mkclip-view" style=${`--ar:${ratio}`}>
    ${src ? html`<video key=${src} src=${mediaUrl(src)} autoplay loop muted playsinline controls aria-label=${`Clip ${i + 1}`}></video>`
      : c.proxy_err ? html`<span class="small muted">This clip cannot be played here. You can still use it.</span>` : html`<${Spinner} />`}</div>`;
}

export function MakeClip({ d, proxyFormat }) {
  const [text, setText] = useState(d.text || "");
  const [length, setLength] = useState(d.seconds);
  const [sound, setSound] = useState(true);
  const [pick, setPick] = useState(null);
  const box = useRef(null);
  const clips = d.clips || [], work = d.state === "work", idle = !work && !d.blocked;
  useEffect(() => { if (box.current && !work) box.current.focus(); }, []);
  useEffect(() => setPick(null), [clips.length]);                // the newest one shows
  const at = pick == null ? clips.length - 1 : pick;
  const go = () => { if (text.trim() && idle && !d.saving) call("video.mc_start", text, length); };
  const label = d.size ? `Download ${d.size} and make the clip` : clips.length ? "Make another" : "Make the clip";
  const min = d.times && d.times[d.lengths.indexOf(length)];
  const ratio = d.w && d.h ? d.w / d.h : 16 / 9;
  const foot = html`${work ? html`<${Button} kind="ghost" icon="stop" title=${T.stop} disabled=${d.stopping}
      onClick=${() => call("video.mc_cancel")}>${d.stopping ? "Stopping…" : "Stop"}<//>` : null}
    <span class="grow"></span>
    <${Button} title=${work ? T.close : undefined} onClick=${() => call("video.mc_close")}>Close<//>
    ${idle ? html`<${Button} kind=${clips.length ? undefined : "primary"} title=${T.go} disabled=${!text.trim() || d.saving} onClick=${go}>${label}<//>` : null}
    ${clips.length ? html`<${Button} kind="primary" title=${T.use} busy=${d.saving} onClick=${() => call("video.mc_use", at, sound)}>Use this clip<//>` : null}`;
  return html`<${Modal} dock="mkclip" title="Make a clip" icon="video" wide onClose=${() => call("video.mc_close")} footer=${foot}>
    <div class="stack mkclip" style="gap:12px">
      <div class="row" style="gap:10px"><span class="mono ellip" ...${tip(d.name)}>${d.name}</span>
        <span class="muted small nw">${[d.w ? `${d.w} × ${d.h}` : "", d.own ? secs(d.own) : ""].filter(Boolean).join(", ")}</span></div>
      <textarea ref=${box} class="area" rows="3" maxlength="600" value=${text} disabled=${!idle} aria-label="What happens in the clip"
        placeholder=${d.still ? "What is in the picture, and what moves? For example: a dark castle on a hill at night, lightning flashes behind it, bats fly past the moon"
          : "What happens in it? For example: a red sports car drives along a coast road at sunset, its wheels spin, the palms sway in the wind"}
        onInput=${(e) => setText(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } }}></textarea>
      <div class="row wrap" style="gap:10px 16px">
        ${d.still ? html`<div class="row mkclip-still" style=${`gap:10px;--ar:${ratio}`}><img src=${thumbUrl(d.still.path, 120, 90)} alt="" />
            <span class="ellip" ...${tip(d.still.name)}>${d.still.name}</span>
            <${Button} size="sm" title=${T.unpick} disabled=${!idle} onClick=${() => call("video.mc_unpick")}>Remove<//></div>`
          : html`<${Button} size="sm" icon="image" title=${T.pick} disabled=${!idle} onClick=${() => call("video.mc_pick")}>Start from a picture…<//>`}
        <span class="grow"></span>
        <div class="row" style="gap:8px"><span class="nw">Length</span>
          <${Seg} value=${length} options=${d.lengths.map((n) => ({ value: n, label: secs(n) }))} onChange=${setLength} disabled=${!idle} /></div>
      </div>
      ${d.state === "error" ? html`<${Note} kind="err">${d.error}<//>` : null}
      ${idle ? html`<p class="mkclip-p">${min ? `A clip of ${secs(length)} takes about ${min} min on this PC.` : "Working out how long this PC needs…"}${
        d.size ? ` The first time also downloads the clip maker once (${d.size}).` : ""} ${lengthNote(d.fit, length)}</p>` : null}
      ${idle && d.free ? html`<${Note} kind="warn">${`Making a clip needs about 9 GB of free memory. This PC has ${d.free} GB free now. Close other programs first.`}<//>` : null}
      ${idle && !clips.length ? html`<p class="mkclip-p muted">${d.still
          ? "Say what is in the picture as well as what moves. PAD draws the picture again for every frame, so the clip comes close to it but is not exact. Lettering comes out garbled."
          : "Say what is in the clip, then what moves. It is good at places, creatures and things that move. Lettering comes out garbled."} English works best.</p>
        <p class="mkclip-p muted">The processor does the work, and nothing is uploaded.${d.free ? "" : " It needs about 9 GB of free memory."}</p>
        <p class="mkclip-p muted small">Uses FastWan2.2 and UMT5 (Apache 2.0) and TAEHV (MIT), run by stable-diffusion.cpp (MIT).</p>` : null}
      ${work ? html`<div class="stack" style="gap:6px"><div class=${cx("pbar", d.pct ? "live" : "busy")} role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow=${d.pct}>
          <i style=${d.pct ? `width:${d.pct}%` : ""}></i></div>
        <div class="row small muted"><span>${d.stopping ? "Stopping…" : d.said}</span><span class="grow"></span><span>${d.stopping ? "" : d.left}</span></div></div>` : null}
      ${clips.length ? html`<${Player} key=${clips[at].path} c=${clips[at]} i=${at} ratio=${ratio} proxyFormat=${proxyFormat} />
        <div class="row wrap" style="gap:10px 16px">
          ${clips.length > 1 ? html`<${Seg} value=${at} options=${clips.map((_c, i) => ({ value: i, label: `Clip ${i + 1}` }))} onChange=${setPick} />` : null}
          <span class="muted small ellip grow" ...${tip(clips[at].text)}>${clips[at].text}</span></div>` : null}
      ${d.has_sound && !d.blocked ? html`<${Check} checked=${sound} onChange=${setSound} label="Keep the original's sound" title=${T.sound} />` : null}
    </div>
  <//>`;
}
