// PAD-2336 Translate: the window that puts a game's on-screen lines (Text tab) or its callouts (Audio tab) in another
// language. Python (webui/translate.py) holds the rows and does the work; the window is open while the tab's "tr" state is
// there. The rows come through tr_rows, only those that changed since the last time.

import { html, cx, useEffect, useMemo, useRef, useState, Button, Check, Field, Icon, Modal, Note, Progress, Seg, Select,
         Table, tip, mediaUrl, call } from "../core/ui.js";
import { useNs } from "../core/store.js";

const FILTERS = [{ value: "all", label: "All" }, { value: "look", label: "To check" }, { value: "on", label: "Ticked" }];
const OPEN = {
  text: "Puts the words on the machine's display in German, French, Spanish or Italian. You can check and change every line before it is used.",
  audio: "Speaks the game's callouts in German, French, Spanish or Italian. You can check and change the words of each one first.",
};

export function TranslateButton({ ns, s, disabled }) {
  if (!s.tr_offered) return null;
  return html`<${Button} title=${OPEN[ns]} disabled=${disabled} onClick=${() => call(`${ns}.tr_open`)}>Translate…<//>`;
}

// [what the Note column says, its tooltip, colour]
function noteOf(r) {
  if (r.state === "codes") return ["Needs your words", "The game fills in a number or a name in this line. Keep its codes, such as %d, in the same order.", "warn"];
  if (r.source === "same") return ["Stays as it is", "This line reads the same in both languages.", "dim"];
  if (!r.to) return ["", "", ""];
  if (r.state === "slot") return ["Too long", "The game has no room to store a line this long. Use fewer letters.", "warn"];
  if (r.state === "long") return r.name ? ["Longer than the original", "The spoken line runs longer than the game's own. The game may cut it off or talk over it.", "warn"]
    : ["Runs off its box", "This line is wider than its place on the display. Use fewer letters.", "warn"];
  if (r.state === "letters") return ["Letters missing", "The font of this line does not have all of these letters.", "warn"];
  if (r.taken) return r.name ? ["Has a replacement", "You already picked a sound for this callout. Tick it to use the translation instead.", ""]
    : ["Already changed", "You changed this line on the Text tab. Tick it to use the translation instead.", ""];
  if (r.sure === false && r.source !== "you") return ["Listen first", "The app is not sure what this callout says. Play the original, then put the words right.", "warn"];
  if (r.look) return ["Read it over", "The app is not sure of this translation.", "warn"];
  if (r.state === "maybe") return ["Fit not checked", "The app does not know the box this line is drawn in, and it is longer than the original.", "warn"];
  if (r.used) return ["In use", r.name ? "This callout is replaced by the spoken line." : "This line is on the Text tab.", "ok"];
  if (r.state === "shrink") return [`Fits at ${r.size}% size`, "The letters of this line are made a little smaller so it fits.", ""];
  if (r.source === "you") return ["Your words", "", ""];
  if (r.source === "game") return ["The game's own", "The game already has this line in that language.", ""];
  return ["", "", ""];
}

function useRows(ns, tr) {
  const [rows, setRows] = useState([]);
  const at = useRef({ rev: 0, by: new Map(), asking: false });
  useEffect(() => {
    const a = at.current;
    if (a.asking || a.rev >= tr.rev) return;
    a.asking = true;
    call(`${ns}.tr_rows`, a.rev).then((got) => {
      a.asking = false;
      if (!got) return;
      for (const r of got.rows) a.by.set(r.key, r);
      a.rev = got.rev;
      setRows([...a.by.values()]);
    }, () => { a.asking = false; });
  }, [tr.rev, rows]);
  return rows;
}

function Voices({ ns, tr, busy }) {
  const [open, setOpen] = useState(false);
  const list = tr.voices || [];
  if (!list.length) return null;
  const pick = (v) => html`<label class="tr-voice" key=${v.id}><span class="ellip" ...${tip(v.label)}>${v.label}</span>
    <span class="small dim nw">${v.n.toLocaleString()}</span>
    <${Select} sm value=${v.voice} options=${tr.choices || []} disabled=${busy} width=${140} onChange=${(x) => call(`${ns}.tr_voice`, v.id, x)} /></label>`;
  if (list.length === 1) return html`<div class="tr-voices">${pick(list[0])}</div>`;
  return html`<div class="tr-voicebox">
    <button type="button" class="tr-fold" aria-expanded=${open} onClick=${() => setOpen(!open)}><${Icon} name=${open ? "down" : "right"} />
      <span>${`Voices for ${list.length} speakers`}</span></button>
    ${open ? html`<div class="tr-voices">${list.map(pick)}</div>` : null}</div>`;
}

export function TranslateModal({ ns }) {
  const s = useNs(ns);
  return s.tr ? html`<${Window} ns=${ns} tr=${s.tr} />` : null;
}

function Window({ ns, tr }) {
  const speech = ns === "audio";
  const rows = useRows(ns, tr);
  const [filter, setFilter] = useState("all");
  const [find, setFind] = useState("");
  const [asked, setAsked] = useState("");              // the line whose sound is being made
  const sound = useRef(null);
  const busy = tr.busy || "";
  const heard = tr.heard;
  const quiet = () => { if (sound.current) { sound.current.pause(); sound.current = null; } };
  useEffect(() => quiet, []);
  useEffect(() => {
    if (!heard) return;
    quiet();
    const a = new Audio(mediaUrl(heard.path));
    a.addEventListener("loadedmetadata", () => { a.currentTime = heard.start; a.play().catch(() => {}); });
    a.addEventListener("timeupdate", () => { if (a.currentTime >= heard.end) a.pause(); });
    sound.current = a;
  }, [heard && heard.id]);

  const n = useMemo(() => {
    const c = { todo: 0, on: 0, look: 0, used: 0 };
    for (const r of rows) {
      if (!r.source) c.todo += 1;
      if (r.on) c.on += 1;
      if (r.used) c.used += 1;
      if (toCheck(r)) c.look += 1;
    }
    return c;
  }, [rows]);
  const shown = useMemo(() => {
    const q = find.trim().toLowerCase();
    return rows.filter((r) => (filter === "all" || (filter === "on" ? r.on : toCheck(r)))
      && (!q || r.en.toLowerCase().includes(q) || r.to.toLowerCase().includes(q)));
  }, [rows, filter, find]);
  const can = shown.filter((r) => r.can);
  const allOn = can.length > 0 && can.every((r) => r.on);
  const lang = ((tr.langs || []).find((x) => x.value === tr.lang) || {}).label || "";
  const word = lang.split(" ")[0];
  const cant = !!busy || !!tr.download || !!tr.why;
  const started = rows.length > n.todo;
  const hear = (r) => { setAsked(r.key); quiet(); call(`${ns}.tr_hear`, r.key); };

  const columns = [
    { key: "on", width: "34px", label: html`<input type="checkbox" checked=${allOn} disabled=${!!busy || !can.length} aria-label="Tick every line shown"
        onChange=${(e) => call(`${ns}.tr_tick`, can.map((r) => r.key), e.target.checked)} />`,
      render: (r) => html`<input type="checkbox" checked=${r.on} disabled=${!!busy || !r.can} aria-label=${`Use ${r.en}`}
        onChange=${(e) => call(`${ns}.tr_tick`, [r.key], e.target.checked)} />` },
    { key: "en", width: "minmax(0,1fr)", label: "English", render: (r) => html`<span class="ellip" ...${tip(speech ? `${r.name}: ${r.en}` : r.en)}>${r.en}</span>` },
    { key: "to", width: "minmax(0,1fr)", label: word, render: (r) => html`<input class="tr-words" type="text" key=${r.key} value=${r.to} disabled=${busy === "say" || busy === "load"}
        aria-label=${`${word} for ${r.en}`} spellcheck="false" onKeyDown=${(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
        onChange=${(e) => call(`${ns}.tr_edit`, r.key, e.target.value)} />` },
    ...(speech ? [{ key: "play", width: "76px", label: "", render: (r) => html`<span class="row tr-play">
        <${Button} size="sm" kind="ghost" icon="audio" label="Hear the original" title="Plays the game's own callout" disabled=${!!busy}
          onClick=${() => call(`${ns}.tr_original`, r.key)} />
        <${Button} size="sm" kind="ghost" icon="play" label="Hear it" title="Speaks this line now" busy=${busy === "hear" && asked === r.key}
          disabled=${cant || !r.to} onClick=${() => hear(r)} /></span>` }] : []),
    { key: "note", width: "170px", label: "Note", render: (r) => { const [t, why, c] = noteOf(r);
      return html`<span class=${cx("ellip small", c && `tr-${c}`)} ...${tip(why)}>${t}</span>`; } },
  ];
  const work = { listen: "Listening", load: "Reading the project", translate: "Translating", fetch: "Downloading", say: "Speaking" }[busy];
  const apply = speech ? (n.on === 1 ? "Speak 1 callout" : `Speak ${n.on.toLocaleString()} callouts`)
    : (n.on === 1 ? "Use 1 line" : `Use ${n.on.toLocaleString()} lines`);
  const close = () => { quiet(); call(`${ns}.tr_close`); };
  return html`<${Modal} title=${speech ? "Translate the callouts" : "Translate the text"} icon=${speech ? "audio" : "text"} xwide cls="tr-modal" sticky onClose=${close}
    footer=${html`<span class="grow small muted">${tr.said || (speech ? "Ticked callouts get the spoken line as their replacement."
        : "Ticked lines go on the Text tab, ready for Write.")}</span>
      ${busy && busy !== "load" && busy !== "hear" ? html`<${Button} icon="stop" onClick=${() => call(`${ns}.tr_stop`)}>Stop<//>` : html`<${Button} onClick=${close}>Close<//>`}
      ${n.todo || !started ? html`<${Button} kind=${started ? "" : "primary"} busy=${busy === "translate"} disabled=${cant || !n.todo} onClick=${() => call(`${ns}.tr_start`)}>${
        started ? `Translate ${n.todo.toLocaleString()} more` : "Translate"}<//>` : null}
      <${Button} kind=${started ? "primary" : ""} icon=${speech ? "mic" : "check"} busy=${busy === "say"} disabled=${(speech ? cant : !!busy) || !(n.on || n.used)}
        onClick=${() => { quiet(); call(`${ns}.tr_apply`); }}>${apply}<//>`}>
    <div class="tr-body">
      ${tr.why ? html`<${Note} kind="warn">${tr.why}<//>` : null}
      ${tr.need === "words" && tr.can_listen && busy !== "listen" && busy !== "load" ? html`<div class="row tr-tools">
        <span class="grow">The app has not listened to the callouts yet. This takes a few minutes, once.</span>
        <${Button} icon="audio" kind="primary" disabled=${!!busy} title="Writes down what is said in each sound, so it can be translated"
          onClick=${() => call(`${ns}.tr_listen`)}>Listen<//></div>` : null}
      ${tr.need === "words" && !tr.can_listen ? html`<${Note} kind="warn">The app does not know yet what the callouts say. On the Extract tab, tick Auto-name call-outs and press Auto-name now.<//>` : null}
      <div class="row tr-tools">
        <span class="lbl nw">Language</span><${Select} value=${tr.lang} options=${tr.langs} disabled=${!!busy} width=${190} onChange=${(v) => call(`${ns}.tr_lang`, v)} />
        <${Seg} value=${filter} options=${FILTERS.map((f) => (f.value === "look" && n.look ? { ...f, label: `${f.label} (${n.look.toLocaleString()})` } : f))} onChange=${setFilter} />
        <span class="grow"></span><${Field} cls="search" value=${find} placeholder="Search" onChange=${setFind} prefix=${html`<${Icon} name="search" />`} />
      </div>
      ${tr.download && !tr.why && busy !== "fetch" && busy !== "load" ? html`<div class="row tr-tools">
        <span class="grow">${speech ? `${word} and the voices are a ${Math.round(tr.download / 1e6)} MB download, once. After that they work offline.`
          : `${word} is a ${Math.round(tr.download / 1e6)} MB download, once. After that it works offline.`}</span>
        <${Button} icon="download" kind="primary" disabled=${!!busy} onClick=${() => call(`${ns}.tr_fetch`)}>Download<//></div>` : null}
      ${work ? html`<div class="row tr-tools"><span class="nw">${work}</span><div class="grow"><${Progress} pct=${tr.percent || 0} busy=${!tr.total && !tr.percent} /></div>
        <span class="mono nw small">${busy === "fetch" ? `${tr.percent || 0}%` : tr.total ? `${tr.done.toLocaleString()} of ${tr.total.toLocaleString()}` : ""}</span></div>` : null}
      ${tr.error ? html`<${Note} kind="err">${tr.error}<//>` : null}
      ${speech ? html`<${Voices} ns=${ns} tr=${tr} busy=${!!busy} />` : null}
      <${Table} cls="tr-table" columns=${columns} rows=${shown} rowKey=${(r) => r.key}
        empty=${html`<div class="tr-empty small muted">${busy === "load" ? "" : rows.length ? "Nothing here." : tr.need && tr.need !== "words" && tr.need !== "none" ? tr.need : "There is nothing to translate."}</div>`} />
    </div>
  <//>`;
}

const toCheck = (r) => !!(r.source && r.source !== "same" && !r.used && (!r.good || r.taken) && !(r.source === "you" && r.on)) || r.state === "codes";
