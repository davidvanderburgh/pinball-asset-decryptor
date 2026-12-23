// PAD-2284 Voice studio: make a callout for one sound of the Audio tab. Type a line and a voice on this computer
// speaks it, or record one; the part between the two handles is kept. Python (webui/voice_studio.py) does the work and
// holds the state (the audio tab's "voice" key); this draws it.

import { html, useEffect, useLayoutEffect, useRef, useState, Button, Select, Seg, Modal, Note, Progress,
  mediaUrl, call, cx } from "../core/ui.js";
import { useEvent } from "../core/store.js";
import { WaveBand, soundClock, useLevels } from "../core/soundmeter.js";

export const SHORTEST = 0.05;      // seconds kept at the least (voice_takes.SHORTEST)
export const SPEEDS = [0.7, 0.8, 0.9, 1, 1.1, 1.2, 1.35, 1.5].map((v) => ({ value: String(v), label: v === 1 ? "Normal" : `${v}×` }));
export const secs = (t) => `${(Math.round(t * 10) / 10).toFixed(1)} s`;
const words = (list) => list.join(", ");

// the take on a waveform, with a handle at each end of the part that is kept. With *slide*, the part between them can be
// dragged along the sound as it is (PAD-2313); *step*: seconds an arrow key moves
export function Take({ take, part, setPart, heard, slide, step: by = 0.01 }) {
  const box = useRef(null), audio = useRef(null), clock = useRef(null);
  const [playing, setPlaying] = useState(false);
  const cur = useRef(part); cur.current = part;
  const total = take.seconds;
  const levels = useLevels("audio.levels", take.path, take.id);
  const at = (t) => box.current && box.current.style.setProperty("--at", (total > 0 ? Math.min(1, t / total) : 0).toFixed(5));
  const stop = () => { if (audio.current) audio.current.pause(); setPlaying(false); };
  const play = async () => {
    const a = audio.current;
    if (!a) return;
    a.currentTime = cur.current.start;
    try { await a.play(); setPlaying(true); } catch (e) { setPlaying(false); }
  };
  useEffect(() => {
    const a = new Audio(mediaUrl(take.path));
    a.preload = "auto";
    a.addEventListener("ended", () => setPlaying(false));
    audio.current = a;
    clock.current = soundClock(a);
    at(cur.current.start);
    if (heard && heard.current !== take.id) { heard.current = take.id; play(); }     // a line just spoken plays by itself, once
    return () => { a.pause(); a.removeAttribute("src"); setPlaying(false); };
  }, [take.path]);
  useEffect(() => {
    if (!playing) { at(cur.current.start); return undefined; }
    let raf = requestAnimationFrame(function step() {
      const a = audio.current;
      if (a.currentTime >= cur.current.end) { stop(); return; }
      at(clock.current(cur.current.end));
      raf = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(raf);
  }, [playing]);
  useLayoutEffect(() => { if (!playing) at(part.start); }, [part.start]);
  const move = (which, t) => {
    const p = cur.current, len = p.end - p.start;
    const to = Math.max(0, Math.min(t, total - len));
    const next = which === "band" ? { ...p, start: to, end: to + len } : which === "start" ? { ...p, start: Math.max(0, Math.min(t, p.end - SHORTEST)) }
      : { ...p, end: Math.min(total, Math.max(t, p.start + SHORTEST)) };
    cur.current = next;
    setPart(next);
  };
  const from = (which) => cur.current[which === "band" ? "start" : which];
  const drag = (which) => (e) => {
    if (e.button) return;
    e.preventDefault();
    stop();
    const h = e.currentTarget, r = box.current.getBoundingClientRect();
    const off = e.clientX - (r.left + (from(which) / total) * r.width);   // where in the handle it was taken
    h.focus();
    h.setPointerCapture(e.pointerId);
    const go = (ev) => move(which, ((ev.clientX - off - r.left) / Math.max(1, r.width)) * total);
    const end = () => { h.removeEventListener("pointermove", go); h.removeEventListener("pointerup", end); h.removeEventListener("pointercancel", end); };
    h.addEventListener("pointermove", go); h.addEventListener("pointerup", end); h.addEventListener("pointercancel", end);
  };
  const key = (which) => (e) => {
    const step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
    if (step) move(which, from(which) + step * by * (e.shiftKey ? 10 : 1));
    else if (e.key === "Home") move(which, 0);
    else if (e.key === "End") move(which, total);
    else return;
    e.preventDefault();
    stop();
  };
  const pct = (t) => `${(t / total) * 100}%`;
  const handle = (which, label) => html`<i class=${`vs-handle ${which}`} style=${`left:${pct(part[which])}`} tabindex="0" role="slider"
    aria-label=${label} aria-valuemin="0" aria-valuemax=${total.toFixed(2)} aria-valuenow=${part[which].toFixed(2)}
    onPointerDown=${drag(which)} onKeyDown=${key(which)}></i>`;
  return html`<div class="row vs-take">
    <${Button} icon=${playing ? "stop" : "play"} onClick=${() => (playing ? stop() : play())}>${playing ? "Stop" : "Play"}<//>
    <div class=${cx("vs-wave", playing && "on")} ref=${box}>
      ${levels ? html`<${WaveBand} data=${levels} />` : null}
      <i class="vs-off" style=${`left:0;width:${pct(part.start)}`}></i>
      <i class="vs-off" style=${`left:${pct(part.end)};right:0`}></i>
      ${playing ? html`<i class="aud-head"></i>` : null}
      ${slide ? html`<i class="vs-band" style=${`left:${pct(part.start)};width:${pct(part.end - part.start)}`} tabindex="0" role="slider"
        aria-label="Kept part" aria-valuemin="0" aria-valuemax=${total.toFixed(2)} aria-valuenow=${part.start.toFixed(2)}
        onPointerDown=${drag("band")} onKeyDown=${key("band")}></i>` : null}
      ${handle("start", "Start of the kept part")}${handle("end", "End of the kept part")}
    </div></div>`;
}

// what the microphone hears, newest at the right
function Live() {
  const [got, setGot] = useState({ peaks: [], seconds: 0 });
  useEvent("voice_level", (e) => setGot((g) => ({ peaks: [...g.peaks.slice(-119), e.peak], seconds: e.seconds })));
  return html`<div class="row vs-take"><div class="vs-wave vs-live" aria-hidden="true">
      ${got.peaks.map((p) => html`<i style=${`height:${Math.max(2, Math.min(100, Math.sqrt(p) * 100))}%`}></i>`)}</div>
    <span class="mono nw vs-clock">${secs(got.seconds)}</span></div>`;
}

export function VoiceModal({ data, v, onClose }) {
  const [kind, setKind] = useState(data.kind);
  const [text, setText] = useState("");
  const [voice, setVoice] = useState(data.voice);
  const [speed, setSpeed] = useState(String(data.speed));
  const [mic, setMic] = useState(data.input);
  const [mics, setMics] = useState(null);
  const [parts, setParts] = useState({});
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const st = v || {};
  const busy = st.busy || "";
  const take = (st.takes || {})[kind];
  const part = take ? (parts[take.id] || { start: take.start, end: take.end }) : null;
  const close = () => { call("audio.voice_close"); onClose(); };
  useEffect(() => { if (kind === "record" && !mics) call("audio.voice_inputs").then((m) => setMics(m || { why: "", names: [] })); }, [kind]);
  const heard = useRef(0);
  const shown = useRef(false);          // Python closed it (another maker was picked): it goes from the page as well
  useEffect(() => { if (v) shown.current = true; else if (shown.current) onClose(); }, [!v]);
  useEffect(() => { setErr(""); }, [kind, take && take.id]);
  const say = () => { if (text.trim() && !busy && !st.download) call("audio.voice_say", text, voice, Number(speed)); };
  const use = async () => {
    setSaving(true);
    const got = await call("audio.voice_use", kind, part.start, part.end);
    setSaving(false);
    if (got === true) onClose(); else setErr(got || "The take could not be saved.");
  };
  const names = (mics && mics.names) || [];
  const locked = !!st.recording || busy === "mic" || busy === "keep" || busy === "say";
  const typing = data.why_type ? html`<${Note} kind="warn">${data.why_type}<//>` : html`
    <textarea class="area" rows="3" maxlength=${data.max} value=${text} autoFocus aria-label="What the voice says"
      placeholder="Type what the voice says" onInput=${(e) => setText(e.target.value)}
      onKeyDown=${(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); say(); } }}></textarea>
    <div class="row vs-line">
      <span class="lbl nw">Voice</span><${Select} value=${voice} options=${data.voices} onChange=${setVoice} width=${210} />
      <span class="lbl nw">Speed</span><${Select} value=${speed} options=${SPEEDS} onChange=${setSpeed} width=${96} />
      <span class="grow"></span>
      ${st.download ? null : html`<${Button} icon="audio" kind=${take ? "" : "primary"} busy=${busy === "say"} disabled=${!text.trim() || locked}
        onClick=${say}>Speak<//>`}
    </div>
    ${st.download ? html`<div class="row vs-line">
      ${busy === "fetch" ? html`<span class="nw">Downloading the voices</span><div class="grow"><${Progress} pct=${st.percent || 0} /></div>
          <span class="mono nw">${`${st.percent || 0}%`}</span><${Button} onClick=${() => call("audio.voice_fetch_stop")}>Stop<//>`
        : html`<span class="grow">${`The voices are a ${Math.round(st.download / 1e6)} MB download, once. After that they work offline.`}</span>
          <${Button} icon="download" kind="primary" onClick=${() => call("audio.voice_fetch")}>Download<//>`}
    </div>` : null}`;
  const recording = mics && mics.why ? html`<${Note} kind="warn">${mics.why}<//>` : html`
    <div class="row vs-line">
      <span class="lbl nw">Microphone</span>
      <${Select} value=${names.includes(mic) ? mic : ""} disabled=${locked} onChange=${setMic} width=${300}
        options=${[{ value: "", label: "The computer's own choice" }, ...names.map((n) => ({ value: n, label: n }))]} />
      <span class="grow"></span>
      ${st.recording ? html`<${Button} icon="stop" kind="primary" onClick=${() => call("audio.voice_record_stop")}>Stop recording<//>`
        : html`<${Button} icon="mic" kind=${take ? "" : "primary"} busy=${busy === "mic" || busy === "keep"} disabled=${!mics}
            onClick=${() => call("audio.voice_record_start", names.includes(mic) ? mic : "")}>${take ? "Record again" : "Record"}<//>`}
    </div>`;
  const kept = part ? part.end - part.start : 0;
  const error = err || st.error;
  return html`<${Modal} title=${`Voice studio: ${data.name}`} icon="mic" cls="vs-modal" sticky onClose=${close}
    footer=${html`<span class="grow small muted">${data.stock ? `The original is ${secs(data.stock)} long.` : ""}</span>
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind=${take ? "primary" : ""} disabled=${!part || locked} busy=${saving} onClick=${use}>Use in this slot<//>`}>
    <div class="vs-body">
      <${Seg} value=${kind} onChange=${(k) => { if (!locked) setKind(k); }} disabled=${locked}
        options=${[{ value: "type", label: "Type a line" }, { value: "record", label: "Record" }]} />
      ${kind === "type" ? typing : recording}
      ${st.recording ? html`<${Live} />` : take ? html`<${Take} key=${take.id} take=${take} part=${part} heard=${kind === "type" ? heard : null}
          setPart=${(p) => setParts((all) => ({ ...all, [take.id]: p }))} />
        <div class="small">${`${secs(kept)} kept.`}${data.limit && kept > data.limit + 0.02
          ? html` <span class="vs-warn">${`The build cuts it to ${secs(data.limit)}.`}</span>` : null}</div>` : null}
      ${take && !st.recording && take.guessed && take.guessed.length ? html`<div class="small muted">
        ${`Guessed how to say: ${words(take.guessed)}. Spell it the way it sounds to change it.`}</div>` : null}
      ${take && !st.recording && take.clipped ? html`<${Note} kind="warn">The recording is distorted: it was too loud. Move back from the microphone or turn it down, and record again.<//>` : null}
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
    </div><//>`;
}
