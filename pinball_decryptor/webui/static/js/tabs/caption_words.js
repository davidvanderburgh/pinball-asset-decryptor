// PAD-2337: Play options' Captions > Check the words - every callout with its words, to play and correct. *ns*: the tab
// whose rpcs list and save them. A replaced sound that still has the old recording's words comes first; Write leaves it
// without a caption until they are saved. Only Stern's tab ("modes") times the words, so only it has the screen (PAD-2565).
import { html, useState, useEffect, useRef, Modal, Button, Field, Empty, Icon, call, cx, tip, mediaUrl } from "../core/ui.js";
import { CaptionPlayer } from "./caption_pic.js";

const STEP = 150;                                     // rows on the page at a time: a game has up to 2,000 callouts
const WHY = {
  old: "Replaced: check the words",
  takes: "Several takes: no caption",
};
const WHY_TIP = {
  old: "You replaced this sound, and these are the old recording's words. It gets a caption once you save the right ones.",
  takes: "The game picks one of several recordings here, and these are the words of all of them. It gets no caption.",
};

function WordRow({ ns, r, playing, onPlay, onSaved }) {
  const [text, setText] = useState(r.text);
  const [busy, setBusy] = useState(false);
  const dirty = text.trim() !== r.text;
  const save = async () => {
    if (busy || !(dirty || r.why === "old")) return;
    setBusy(true);
    const ok = await call(ns + ".save_caption_words", r.idx, text);
    setBusy(false);
    if (ok) onSaved(r.idx, text.trim().replace(/\s+/g, " "));
  };
  return html`<div class=${cx("cap-row", r.why === "old" && "old")} data-idx=${r.idx}>
    <${Button} size="sm" icon=${playing ? "stop" : "play"} disabled=${!r.path} title=${r.path ? (playing ? "Stop" : "Play this callout") : "The sound's file is not in the project."}
      onClick=${() => onPlay(r, text)} />
    <span class="cap-sec">${r.sec} s</span>
    <input type="text" value=${text} aria-label=${"Words of sound " + r.idx} spellcheck="true"
      onInput=${(e) => setText(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter") save(); }} />
    ${r.why ? html`<span class=${cx("cap-why", r.why === "old" && "warn-ink")} ...${tip(WHY_TIP[r.why])}>${WHY[r.why]}</span>` : null}
    ${dirty || r.why === "old" ? html`<${Button} size="sm" kind="primary" disabled=${busy} onClick=${save}>${dirty ? "Save" : "Words are right"}<//>` : null}
  </div>`;
}

/* PAD-2565: the game's screen beside the list, with the caption of the callout that plays */
function CaptionScreen({ looks, look, shown, audio, onGot }) {
  const [got, setGot] = useState(null);                 // null, or the download's percent
  const [error, setError] = useState("");
  const whole = (look || {}).words === 0;                // word by word is Off
  const get = async () => {
    setError("");
    setGot(0);
    let going = true;                                   // a late answer must not bring the percent back
    const poll = setInterval(async () => {
      const n = await call("modes.caption_timer_progress");
      if (going) setGot(n || 0);
    }, 400);
    const why = await call("modes.caption_timer_get");
    going = false;
    clearInterval(poll);
    setGot(null);
    if (why) setError(why);
    else if (why === "") onGot();
  };
  return html`<div class="cap-screen">
    <${CaptionPlayer} looks=${looks} look=${look} pages=${shown && shown.pages} audio=${audio} />
    ${shown && shown.why ? html`<p class="cap-lead">${shown.why}</p>`
      : shown && shown.get && !whole ? html`<p class="cap-lead">Words come up one at a time as they are said, once PAD has its word timer. Until then a caption shows whole.</p>
        <${Button} size="sm" icon="download" disabled=${got !== null} onClick=${get}>${got === null ? `Download the word timer (${shown.get} MB)` : `Downloading… ${got}%`}<//>`
      : html`<p class="cap-lead">${whole ? "Play a callout to see its caption here." : "Play a callout to see its caption here, each word as it is said."}</p>`}
    ${error ? html`<p class="cap-lead warn-ink">${error}</p>` : null}
  </div>`;
}

export function CaptionWordsDialog({ onClose, ns = "modes", looks, look }) {
  const timer = ns === "modes";                         // the tab that times the words
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [show, setShow] = useState(STEP);
  const [playing, setPlaying] = useState(null);
  const [shown, setShown] = useState(null);             // what the machine shows of the callout played last
  const [audio, setAudio] = useState(null);
  const player = useRef(null);
  const asked = useRef(0);
  const list = useRef(null);
  const stop = () => {
    asked.current += 1;
    if (player.current) { player.current.pause(); player.current = null; }
    setAudio(null);
    setPlaying(null);
  };
  useEffect(() => {
    call(ns + ".caption_words").then((r) => setRows(r || []));
    return () => {
      asked.current += 1;
      if (player.current) player.current.pause();
      if (timer) call("modes.caption_close");
    };
  }, []);
  // the callouts in sight are timed ahead, so playing one starts at once
  const ahead = () => {
    const box = timer && list.current && list.current.getBoundingClientRect();
    if (!box) return;
    const seen = [...list.current.querySelectorAll(".cap-row")].filter((e) => {
      const b = e.getBoundingClientRect();
      return b.bottom > box.top && b.top < box.bottom;
    });
    if (seen.length) call("modes.caption_ahead", seen.map((e) => +e.dataset.idx));
  };
  const later = useRef(0);
  const aheadSoon = () => { clearTimeout(later.current); later.current = setTimeout(ahead, 300); };
  useEffect(() => { if (rows) aheadSoon(); return () => clearTimeout(later.current); }, [rows, q]);
  const play = async (r, text) => {
    const again = playing === r.idx;
    stop();
    if (again) return;
    setPlaying(r.idx);
    const mine = asked.current;
    const got = !timer ? null : r.why === "takes" ? { pages: [], get: 0, why: WHY_TIP.takes } : await call("modes.caption_play", r.idx, text);
    if (mine !== asked.current) return;                 // stopped, or another one picked meanwhile
    setShown(got || null);
    const a = new Audio(mediaUrl(r.path));
    a.onended = () => { if (player.current === a) stop(); };
    player.current = a;
    setAudio(a);
    a.play().catch(() => { if (player.current === a) stop(); });
  };
  const saved = (idx, text) => {
    setRows((all) => all.map((r) => (r.idx === idx ? { ...r, text, why: r.why === "old" ? "" : r.why } : r)));
    // the Audio tab may have renamed the sound after its words: its new path comes from Python
    call(ns + ".caption_words").then((r) => r && setRows((all) => all.map((o) => {
      const n = r.find((x) => x.idx === o.idx);
      return n ? { ...o, path: n.path, rel: n.rel } : o;
    })));
  };
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = (rows || []).filter((r) => words.every((w) => r.text.toLowerCase().includes(w) || String(r.idx) === w));
  const old = (rows || []).filter((r) => r.why === "old").length;
  return html`<${Modal} title="Captions: check the words" icon="list" xwide cls="cap-words" onClose=${onClose}
      footer=${html`<span class="small muted">${rows ? `${hits.length.toLocaleString()} of ${rows.length.toLocaleString()} callouts` : ""}</span>
        <span class="grow"></span><${Button} onClick=${onClose}>Close<//>`}>
    <p class="cap-lead">These words show on the game's screen while each callout plays. Clear a callout's words and it gets no caption.</p>
    ${old ? html`<p class="cap-lead warn-ink"><${Icon} name="warn" /> ${old === 1 ? "1 sound you replaced has" : `${old} sounds you replaced have`} the old recording's words. Save the right ones to caption ${old === 1 ? "it" : "them"}.</p>` : null}
    <${Field} type="search" autoFocus placeholder="Search the words" value=${q} onChange=${(v) => { setQ(v); setShow(STEP); }} />
    <div class=${timer ? "cap-cols" : ""}>
    <div class="cap-list" ref=${list} onScroll=${aheadSoon}>
      ${!rows ? html`<${Empty} icon="list" title="Reading the callouts…" />`
        : !hits.length ? html`<${Empty} icon="list" title="No callout has those words" />`
        : hits.slice(0, show).map((r) => html`<${WordRow} ns=${ns} key=${r.idx} r=${r} playing=${playing === r.idx} onPlay=${play} onSaved=${saved} />`)}
      ${hits.length > show ? html`<div class="cap-more"><${Button} size="sm" onClick=${() => setShow(show + STEP)}>Show more<//></div>` : null}
    </div>
    ${timer ? html`<${CaptionScreen} looks=${looks} look=${look} shown=${shown} audio=${audio}
      onGot=${() => { setShown((o) => o && { ...o, get: 0 }); ahead(); }} />` : null}
    </div>
  <//>`;
}
