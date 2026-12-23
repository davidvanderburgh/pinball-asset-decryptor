// PAD-2313 Use part of a song: keep a stretch of a song as one sound's replacement. Python (webui/song_cut.py) reads
// the song and saves the part (the audio tab's "cut" key); this draws it, on the Voice studio's waveform.

import { html, useEffect, useRef, useState, Button, Modal, Note, Spinner, call, cx } from "../core/ui.js";
import { madeLong, parseTime, showTime, startAt } from "../core/songtime.js";
import { SHORTEST, Take } from "./voice.js";

const T = {
  start: "Where the part starts in the song, in minutes and seconds, such as 1:05.5.",
  length: "How much of the song to keep, in minutes and seconds, such as 0:29.",
  fit: "Makes the part as long as the sound it replaces.",
  pick: "Opens another song in this window.",
  use: "Saves the part and makes it the sound's replacement. Your own file is not changed.",
};

// a time to type in; what is typed counts on Enter or on leaving the box
function TimeBox({ id, label, value, title, onSet }) {
  const [text, setText] = useState(null);         // null: not being typed in
  const bad = text !== null && parseTime(text) === null;
  const done = () => {
    const t = text === null ? null : parseTime(text);
    if (t !== null && text !== showTime(value)) onSet(t);
    setText(null);
  };
  return html`<label class="lbl nw" for=${id}>${label}</label>
    <span class=${cx("field sm cut-time", bad && "bad")}><input id=${id} type="text" inputmode="decimal" spellcheck="false" autocomplete="off"
      aria-label=${label} aria-description=${title} aria-invalid=${bad ? "true" : undefined} value=${text === null ? showTime(value) : text}
      onInput=${(e) => setText(e.target.value)} onBlur=${done}
      onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); done(); } }} /></span>`;
}

export function SongCutModal({ data, v, onClose }) {
  const [parts, setParts] = useState({});
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const st = v || {};
  const song = st.song, busy = !!st.busy;
  const part = song ? (parts[song.id] || { start: song.start, end: song.end }) : null;
  const setPart = (p) => { setErr(""); setParts((all) => ({ ...all, [song.id]: p })); };
  const close = () => { call("audio.cut_close"); onClose(); };
  const shown = useRef(false);          // Python closed it (another maker was picked): it goes from the page as well
  useEffect(() => { if (v) shown.current = true; else if (shown.current) onClose(); }, [!v]);
  useEffect(() => { setErr(""); }, [song && song.id]);
  const use = async () => {
    setSaving(true);
    const got = await call("audio.cut_use", part.start, part.end);
    setSaving(false);
    if (got === true) onClose(); else setErr(got || "The part could not be saved.");
  };
  const kept = part ? part.end - part.start : 0;
  const error = err || st.error;
  return html`<${Modal} title=${`Use part of a song: ${data.slot}`} icon="audio" cls="vs-modal" sticky onClose=${close}
    footer=${html`<${Button} kind="ghost" icon="file" title=${T.pick} disabled=${busy || saving} onClick=${() => call("audio.cut_pick")}>Choose another song…<//>
      <span class="grow"></span><${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" title=${T.use} disabled=${!part || busy} busy=${saving} onClick=${use}>Use in this slot<//>`}>
    <div class="vs-body">
      <div class="row cut-song"><b>${st.name || ""}</b>${song && !busy ? html`<span class="mono muted nw">${showTime(song.seconds)}</span>` : null}</div>
      ${busy ? html`<div class="row vs-line"><${Spinner} /><span>Reading the song…</span></div>`
        : song ? html`<${Take} key=${song.id} take=${song} part=${part} setPart=${setPart} slide step=${0.1} />
          <div class="row vs-line">
            <${TimeBox} id="cut-start" label="Starts at" title=${T.start} value=${part.start}
              onSet=${(t) => setPart(startAt(part, t, song.seconds, SHORTEST))} />
            <${TimeBox} id="cut-length" label="Length" title=${T.length} value=${kept}
              onSet=${(t) => setPart(madeLong(part, t, song.seconds, SHORTEST))} />
            <span class="grow"></span>
            ${data.stock ? html`<${Button} title=${T.fit} disabled=${song.seconds <= data.stock || Math.abs(kept - data.stock) < 0.005}
              onClick=${() => setPart(madeLong(part, data.stock, song.seconds, SHORTEST))}>As long as the original<//>` : null}
          </div>
          <div class="small muted">${data.stock ? html`<span>${`The original is ${showTime(data.stock)} long.`}</span> ` : null}
            ${data.limit && kept > data.limit + 0.02 ? html`<span class="vs-warn">${`The build cuts it to ${showTime(data.limit)}.`}</span> ` : null}
            <span>Drag the ends to change the length, or drag the part between them to move it along the song.</span></div>` : null}
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
    </div><//>`;
}
