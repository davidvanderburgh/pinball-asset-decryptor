// PAD-2221: a mode's own notes, a free-form page the mode maker writes for themselves or for whoever they share the
// mode with. One page for every maker: the Stern Modes tab (form, blocks and C modes), the JJP-style makers' Modes
// tab and the Video modes tab. The words are kept in a file beside the mode (core/mode_notes.py), which the game
// never reads, so a notes edit never rebuilds the mode.
import { html, useEffect, useRef, useState } from "../core/ui.js";
import { tabKey } from "../core/tabkey.js";

const CSS = "/static/css/tabs/modes_notes.css";
if (typeof document !== "undefined" && !document.querySelector(`link[href="${CSS}"]`)) {
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = CSS;
  document.head.appendChild(l);
}

export const NOTES_TIP = "Your own notes on this mode: what it does, how to play it, what is left to do.";
const ABOUT = "Your own notes on this mode, for you or anyone you share it with. They go wherever the mode goes, and the game never reads them.";
const PLACEHOLDER = "What this mode does, how to set it up, what to try next…";

// id: which mode the words belong to (a slug or a mode file); text: the words on disk; save(text) -> {ok, error}
export function NotesPage({ id, text, save, compact }) {
  const [v, setV] = useState(text || "");
  const [state, setState] = useState("");
  const timer = useRef(null);
  const typed = useRef(false);
  const last = useRef({ id, v: text || "" });
  const flush = () => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    const { id: who, v: words, saved } = last.current;
    if (!typed.current || words === saved) return;
    typed.current = false;
    last.current.saved = words;
    Promise.resolve(save(words, who)).then((r) => {
      setState(r && r.ok === false ? (r.error || "The notes could not be saved.") : "saved");
    });
  };
  // another mode opened: keep what was typed in the last one, then show this one's
  useEffect(() => {
    flush();
    last.current = { id, v: text || "", saved: text || "" };
    typed.current = false;
    setV(text || "");
    setState("");
  }, [id]);
  // the words on disk changed (a save came back) while nothing is waiting to be kept
  useEffect(() => { if (!typed.current) { setV(text || ""); last.current.v = text || ""; last.current.saved = text || ""; } }, [text]);
  useEffect(() => () => flush(), []);
  const onInput = (e) => {
    const words = e.currentTarget.value;
    setV(words);
    last.current.v = words;
    typed.current = true;
    setState("typing");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(flush, 600);
  };
  const said = state === "saved" ? "Saved." : state === "typing" ? "" : state;
  return html`<div class=${"mode-notes" + (compact ? " compact" : "")}>
    <div class="mode-notes-hd">
      <span class="muted">${ABOUT}</span>
      <span class="grow"></span>
      ${said ? html`<span class=${state === "saved" ? "muted" : "err"}>${said}</span>` : null}
    </div>
    <textarea class="mode-notes-text" value=${v} placeholder=${PLACEHOLDER} spellcheck=${true}
      onInput=${onInput} onKeyDown=${(e) => tabKey(e)} onBlur=${flush}></textarea>
  </div>`;
}
