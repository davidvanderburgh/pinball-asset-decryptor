// Video modes: a game from a sentence (PAD-2783). The sentence, then what PAD made of it with the words it has no use
// for, then the pictures and sounds as they come. Python half: webui/vmode_words_ui.py (the "words" key).

import { html, useEffect, useRef, useState, Button, Check, Field, Icon, Modal, Note, Progress, Spinner, tip, call, cx, thumbUrl } from "../core/ui.js";

const WRITER = "The first time, this downloads a 4 GB language model (Qwen3-4B, Apache 2.0). It runs on this PC.";

export const PLAN_IT = "Turns the sentence into a game and shows you the plan. Nothing is painted until you say so.";

/** The sentence's box: at the top of New video mode, whose main button plans it (*onText* hears what is typed), and in the
 *  window of its own, with a button here. */
export function SentenceBox({ w, onText, onEnter }) {
  const [text, setText] = useState((w && w.text) || "");
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.focus(); }, []);
  if (!w) return null;
  if (w.blocked) return html`<${Note} kind="warn">${w.blocked}<//>`;
  const go = () => { if (text.trim()) call("vmodes.vw_write", text); };
  return html`<div class="stack vmw-box">
    <textarea ref=${box} class="nmw-brief" rows="2" value=${text} maxlength="400" placeholder=${w.example} aria-label="What happens in the game"
      onInput=${(e) => { setText(e.currentTarget.value); if (onText) onText(e.currentTarget.value); }}
      onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); go(); if (onEnter) onEnter(); } }}></textarea>
    <div class="nmw-words-row">
      ${onText ? null : html`<${Button} icon="edit" disabled=${!text.trim()} onClick=${go} title=${PLAN_IT}>Plan it<//>`}
      <span class="small muted">${w.size ? WRITER : "Say who, where, and what to avoid, shoot or collect. Seconds, lives and points count too."}</span>
    </div>
  </div>`;
}

// what was typed, with the words that are not in the game marked
function Typed({ text, lost }) {
  const out = [];
  let at = 0;
  for (const [a, b] of lost || []) {
    out.push(text.slice(at, a), html`<span class="nmw-lost">${text.slice(a, b)}</span>`);
    at = b;
  }
  return html`<div class="nmw-said">${out}${text.slice(at)}</div>`;
}

const mins = (s) => (s < 90 ? "about " + Math.max(5, Math.round(s / 5) * 5) + " seconds" : "about " + Math.round(s / 60) + " minutes");

function Plan({ w, edit, set }) {
  const p = w.plan, n = p.roles.filter((r) => (edit.roles[r.key] || "").trim()).length;
  return html`<div class="stack vmw-plan">
    <${Typed} text=${w.text} lost=${p.lost} />
    ${p.left.length ? html`<${Note} kind="warn">Not in the game: ${p.left.map((t) => "\u201c" + t + "\u201d").join(", ")}. Make it without, or go back and say it another way.<//>` : null}
    ${p.told.length ? html`<div class="small muted">Only in its title or goal: ${p.told.join(", ")}.</div>` : null}
    ${p.notes.map((t) => html`<${Note} kind="info">${t}<//>`)}
    <div class="vmw-head">
      <label class="stack grow" style="gap:4px"><span class="lbl">Name</span>
        <${Field} value=${edit.name} maxLength=${40} onChange=${(v) => set({ name: v })} title="What the mode is called: on its title card, in the app and in the game's list" /></label>
      <div class="vmw-kind"><b>${p.kind}</b>${p.facts.map((f) => html`<span class="vmw-fact">${f}</span>`)}</div>
    </div>
    <div class="vmw-roles">
      ${p.roles.map((r) => html`<label class="vmw-role" key=${r.key}><span class="lbl">${r.label}</span>
        <${Field} value=${edit.roles[r.key]} maxLength=${160} placeholder=${r.needed ? "Empty: a drawn shape" : "Empty: left out"}
          onChange=${(v) => set({ roles: { ...edit.roles, [r.key]: v } })} title="What gets painted. Change it if you want something else." />
        ${r.own && edit.roles[r.key] === r.text ? html`<span class="small muted vmw-own">PAD's idea</span>` : null}</label>`)}
    </div>
    <div class="stack" style="gap:4px">
      <${Check} checked=${edit.pictures && !p.pictures.blocked} disabled=${!!p.pictures.blocked} onChange=${(v) => set({ pictures: v })}
        label=${"Paint its pictures"} title="Paints each picture above and cuts it out. Off: the game uses simple drawn shapes." />
      <div class="small muted vmw-sub">${p.pictures.blocked || (n + (n === 1 ? " picture, " : " pictures, ") + mins(n * p.pictures.each) + " on this PC"
        + (p.pictures.size ? ", after a " + p.pictures.size + " download the first time." : "."))}</div>
      ${p.sounds.length ? html`<${Check} checked=${edit.sounds && !p.sound.blocked} disabled=${!!p.sound.blocked} onChange=${(v) => set({ sounds: v })}
          label="Make its sounds" title=${"Makes " + p.sounds.map((x) => x.label.toLowerCase() + ": " + x.text).join("; ") + ". Off: the game is silent, and you can add sounds later."} />
        <div class="small muted vmw-sub">${p.sound.blocked || (p.sounds.map((x) => x.text).join(", ") + ". "
          + (mins(p.sound.wait)[0].toUpperCase() + mins(p.sound.wait).slice(1)) + (p.sound.size ? ", after a " + p.sound.size + " download the first time." : "."))}</div>` : null}
    </div>
  </div>`;
}

function Coming({ r }) {
  return html`<div class=${cx("vmw-pic", r.state, r.label === "Background" && "wide")}>
    <div class="vmw-shot">${r.path && r.kind === "picture" ? html`<img key=${r.path} src=${thumbUrl(r.path, 260, 150)} alt="" />`
      : r.state === "work" ? html`<${Spinner} />` : html`<${Icon} name=${r.kind === "sound" ? (r.state === "done" ? "check" : "music") : "image"} />`}</div>
    <b class="small">${r.label}</b><span class="small muted vmw-cap" ...${tip(r.why ? r.text + ": " + r.why : r.text)}>${r.state === "kept" ? (r.kind === "sound" ? "No sound" : "Drawn shape") : r.text}</span>
  </div>`;
}

const fresh = (p) => ({ name: p.name, roles: Object.fromEntries(p.roles.map((r) => [r.key, r.text])), pictures: true, sounds: !!p.sound.on });

/** The window: shown while the "words" key says it is open. */
export function WordsWindow({ w }) {
  const p = w && w.plan;
  const [edit, setEdit] = useState(null);
  useEffect(() => { setEdit(p && w.state === "plan" ? fresh(p) : null); }, [w && w.state, w && w.text]);
  if (!w || !w.open) return null;
  const st = w.state, busy = st === "write" || st === "make";
  const close = () => call("vmodes.vw_close");
  const set = (kw) => setEdit((e) => ({ ...e, ...kw }));
  const stop = html`<${Button} icon="stop" disabled=${w.stopping} onClick=${() => call("vmodes.vw_stop")}
    title=${st === "make" ? "Stops here. You get the game with what is made so far, and drawn shapes for the rest." : "Stops writing the plan"}>Stop<//>`;
  const foot = busy ? html`<span class="grow small muted">${st === "make" ? "You can close this window. It carries on." : ""}</span>${stop}<${Button} onClick=${close}>Close<//>`
    : st === "plan" && edit ? html`<${Button} icon="undo" title="Back to the sentence, to say it another way" onClick=${() => call("vmodes.vw_back")}>Change the sentence<//>
        <span class="grow"></span><${Button} onClick=${close}>Cancel<//>
        <${Button} kind="primary" icon="play" title="Makes the game and opens it in the editor, ready to play"
          onClick=${() => call("vmodes.vw_make", edit.name, edit.roles, edit.pictures, edit.sounds)}>Make it<//>`
    : st === "done" ? html`<span class="grow"></span>${w.ready ? html`<${Button} kind="primary" icon="plus" title="Puts the finished game into the project that is open now" onClick=${() => call("vmodes.vw_keep")}>Add it to this project<//>`
        : html`<${Button} kind="primary" icon="edit" onClick=${() => call("vmodes.vw_edit")}>Open it<//>`}`
    : html`<span class="grow"></span><${Button} onClick=${close}>Close<//>`;
  return html`<${Modal} title="Describe a video mode" icon="play" wide dock="vmwords" cls="vmw-modal" onClose=${close} footer=${foot}>
    <div class="stack" style="gap:12px">
      ${w.error ? html`<${Note} kind="warn">${w.error}<//>` : null}
      ${st === "ask" ? html`<${SentenceBox} key=${w.text} w=${w} />` : null}
      ${st === "write" ? html`<${Typed} text=${w.text} /><div class="vmw-now"><${Spinner} /><span>${w.said}</span></div>
        ${w.pct ? html`<${Progress} pct=${w.pct} />` : null}${w.lines ? html`<pre class="nmw-lines">${w.lines}</pre>` : null}` : null}
      ${st === "plan" && edit ? html`<${Plan} w=${w} edit=${edit} set=${set} />` : null}
      ${st === "make" || st === "done" ? html`<div class="vmw-title">${p.name}</div>
        ${st === "make" ? html`<div class="vmw-now"><span class="grow">${w.said}</span><span class="small muted">${w.left ? w.left + " left" : ""}</span></div>
          <${Progress} pct=${w.pct} />` : null}
        ${(w.notes && st === "done" ? w.notes : []).map((t) => html`<${Note} kind="warn">${t}<//>`)}
        <div class="vmw-pics">${w.pics.map((r, i) => html`<${Coming} key=${i} r=${r} />`)}</div>` : null}
    </div>
  <//>`;
}
