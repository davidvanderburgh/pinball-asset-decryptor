// PAD-2335 Voices on the Audio tab: the toolbar's voice picker (find who says each callout, show one voice, name it,
// replace its lines) and the dialog that speaks a voice's lines with a stock voice. Python (webui/voices.py) does the
// work and holds the state (the audio tab's "voices" and "vsay" keys); this draws it.

import { html, useEffect, useMemo, useRef, useState, Button, Select, Modal, Note, Progress, openMenu, tip, mediaUrl, call } from "../core/ui.js";
import { SPEEDS, secs } from "./voice.js";

const T = {
  find: "Listens to every callout and groups them by who is speaking. Nothing leaves this computer.",
  again: "Listens to the callouts again and groups any new ones. The names you gave and the lines you moved stay.",
  pick: "Shows only the lines of one voice. Right-click a line to move it to another voice.",
  name: "Names this voice. The name goes on all its lines and is kept with the project.",
  replace: "Replaces the lines of this voice together.",
};

export function VoiceTools({ s, onSay }) {
  const v = s.voices;
  if (!v || !(v.offered || v.have) || !s.folder) return null;
  if (v.busy) {
    const pct = v.total ? (v.done * 100) / v.total : 0;
    return html`<span class="row aud-voices"><span class="nw small">${v.busy === "fetch" ? `Downloading ${Math.round(pct)}%`
        : `Listening to ${v.done.toLocaleString()} of ${v.total.toLocaleString()}`}</span>
      <span class="aud-voices-bar"><${Progress} pct=${pct} /></span>
      <${Button} size="sm" icon="stop" onClick=${() => call("audio.voices_stop")}>Stop<//></span>`;
  }
  if (!v.have) return html`<${Button} size="sm" icon="mic" title=${T.find} disabled=${s.running || s.scanning}
    onClick=${() => call("audio.voices_find")}>Find voices<//>`;
  const picked = v.pick !== "";
  const replace = (e) => openMenu(e.currentTarget, [
    { label: "From a folder…", icon: "folder", disabled: s.running, onClick: () => call("audio.voices_from_folder"),
      title: "Pick a folder of your own recordings. Each file replaces the line it is named like." },
    { label: "Speak them…", icon: "mic", disabled: s.running,
      title: "A voice on this computer says the lines. You can change the words first.",
      onClick: async () => { const d = await call("audio.voices_say_open"); if (d) onSay(d); } }]);
  return html`<span class="row aud-voices"><span class="lbl">Voice</span>
    <${Select} sm value=${v.pick} title=${T.pick} width=${190} options=${[{ value: "", label: "All voices" }, ...v.options]}
      onChange=${(x) => call("audio.voices_pick", x)} />
    ${picked && v.pick !== "0" ? html`<${Button} size="sm" icon="edit" title=${T.name} onClick=${() => call("audio.voices_name")}>Name…<//>` : null}
    ${picked ? html`<${Button} size="sm" title=${T.replace} disabled=${s.running} onClick=${replace}>Replace lines…<//>` : null}
    ${!picked && v.offered ? html`<${Button} size="sm" kind="ghost" icon="refresh" title=${T.again} label="Find voices again"
      disabled=${s.running || s.scanning} onClick=${() => call("audio.voices_find")} />` : null}</span>`;
}

export function SayModal({ data, v, onClose }) {
  const [lines, setLines] = useState(data.lines);
  const [voice, setVoice] = useState(data.voice);
  const [speed, setSpeed] = useState(String(data.speed));
  const st = v || {};
  const busy = st.busy || "";
  const [asked, setAsked] = useState("");            // the line whose take is being made
  const sound = useRef(null);
  const close = () => { call("audio.voices_say_close"); onClose(); };
  const shown = useRef(false);                       // Python closed it (another maker was picked): it goes from the page too
  useEffect(() => { if (v) shown.current = true; else if (shown.current) onClose(); }, [!v]);
  const quiet = () => { if (sound.current) { sound.current.pause(); sound.current = null; } };
  useEffect(() => quiet, []);
  const heard = st.heard;
  useEffect(() => {
    if (!heard) return;
    quiet();
    const a = new Audio(mediaUrl(heard.path));
    a.addEventListener("loadedmetadata", () => { a.currentTime = heard.start; a.play().catch(() => {}); });
    a.addEventListener("timeupdate", () => { if (a.currentTime >= heard.end) a.pause(); });
    sound.current = a;
  }, [heard && heard.id]);
  const change = (i, what) => setLines((all) => all.map((x, n) => (n === i ? { ...x, ...what } : x)));
  const ready = useMemo(() => lines.filter((x) => x.on && x.text.trim()), [lines]);
  const all = lines.length > 0 && lines.every((x) => x.on);
  const n = ready.length;
  const cant = !!busy || !!st.download || !!data.why;
  const hear = (x) => { setAsked(x.rel); quiet(); call("audio.voices_say_hear", x.rel, x.text, voice, Number(speed)); };
  const start = () => { quiet(); call("audio.voices_say_start", ready.map((x) => ({ rel: x.rel, text: x.text })), voice, Number(speed)); };
  const finished = st.asked && !busy;
  return html`<${Modal} title=${`Speak the lines of ${data.voice_name}`} icon="mic" wide cls="vsay-modal" sticky onClose=${close}
    footer=${html`<span class="grow small muted">${busy === "say" ? "" : "Each line you tick gets the spoken words as its replacement."}</span>
      ${busy === "say" ? html`<${Button} icon="stop" onClick=${() => call("audio.voices_say_stop")}>Stop<//>`
        : html`<${Button} onClick=${close}>${finished ? "Close" : "Cancel"}<//>`}
      <${Button} kind=${finished ? "" : "primary"} icon="mic" busy=${busy === "say"} disabled=${cant || !n} onClick=${start}>${
        n === 1 ? "Speak 1 line" : `Speak ${n} lines`}<//>`}>
    <div class="vs-body vsay-body">
      ${data.why ? html`<${Note} kind="warn">${data.why}<//>` : null}
      <div class="row vs-line">
        <span class="lbl nw">Voice</span><${Select} value=${voice} options=${data.voices} disabled=${!!busy} onChange=${setVoice} width=${210} />
        <span class="lbl nw">Speed</span><${Select} value=${speed} options=${SPEEDS} disabled=${!!busy} onChange=${setSpeed} width=${96} />
      </div>
      ${st.download && !data.why ? html`<div class="row vs-line">
        ${busy === "fetch" ? html`<span class="nw">Downloading the voices</span><div class="grow"><${Progress} pct=${st.percent || 0} /></div>
            <span class="mono nw">${`${st.percent || 0}%`}</span><${Button} onClick=${() => call("audio.voices_say_stop")}>Stop<//>`
          : html`<span class="grow">${`The voices are a ${Math.round(st.download / 1e6)} MB download, once. After that they work offline.`}</span>
            <${Button} icon="download" kind="primary" onClick=${() => call("audio.voices_say_fetch")}>Download<//>`}
      </div>` : null}
      <div class="vsay-list" role="table">
        <div class="vsay-row vsay-head" role="row"><input type="checkbox" checked=${all} disabled=${!!busy} aria-label="All lines"
            onChange=${(e) => { const on = e.target.checked; setLines((l) => l.map((x) => ({ ...x, on }))); }} />
          <span>Sound</span><span>What it says</span><span class="num">Length</span><span></span></div>
        <div class="vsay-rows">${lines.map((x, i) => html`<div class="vsay-row" role="row" key=${x.rel}>
          <input type="checkbox" checked=${x.on} disabled=${!!busy} aria-label=${`Speak ${x.name}`} onChange=${(e) => change(i, { on: e.target.checked })} />
          <span class="vsay-name"><span class="ellip mono small" ...${tip(x.name)}>${x.name}</span>${x.has ? html`<span class="small vs-warn">Has a replacement</span>` : null}</span>
          <span class="field"><input type="text" value=${x.text} maxlength=${data.max} disabled=${!!busy} placeholder="Type what it says" aria-label=${`Words of ${x.name}`}
            onInput=${(e) => change(i, { text: e.target.value, on: !!e.target.value.trim() })} /></span>
          <span class="num mono small dim">${x.len ? secs(x.len) : ""}</span>
          <${Button} size="sm" kind="ghost" icon="play" label="Hear it" title="Speaks this line now, to listen to." busy=${busy === "hear" && asked === x.rel}
            disabled=${cant || !x.text.trim()} onClick=${() => hear(x)} /></div>`)}</div>
      </div>
      ${busy === "say" ? html`<div class="row vs-line"><span class="nw">${`Line ${Math.min(st.total, (st.done || 0) + 1)} of ${st.total}`}</span>
        <div class="grow"><${Progress} pct=${st.total ? (st.done * 100) / st.total : 0} /></div></div>` : null}
      ${finished ? html`<${Note} kind=${st.made ? "ok" : "warn"}>${`${st.made} of ${st.asked} lines spoken and picked as replacements. Write puts them on the card.`}<//>` : null}
      ${finished && st.nfailed ? html`<${Note} kind="warn">${`Not spoken: ${st.failed.map((f) => `${f.name} (${f.why})`).join(", ")}${
        st.nfailed > st.failed.length ? `, and ${st.nfailed - st.failed.length} more` : ""}`}<//>` : null}
      ${st.error ? html`<${Note} kind="err">${st.error}<//>` : null}
    </div><//>`;
}
