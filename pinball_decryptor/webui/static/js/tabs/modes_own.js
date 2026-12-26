// PAD-2494: the game's own modes on the Modes page of every maker but Stern: a card listing them
// under Your modes, and the page of the one picked, in the editor's place. Python
// (webui/modes_own.py over core/stock_files.py) says which modes there are, what each one takes and
// what its .stock file holds; a control a mode doesn't take isn't drawn.

import { html, useEffect, useRef, useState, Button, Field, Select, Empty, cx, tip, call } from "../core/ui.js";

const num = (v) => String(v || "").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
const words = (v) => String(v || "").split(/[\s,]+/).filter(Boolean);
const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;

// What a file changes, in a few words
function changes(m) {
  const v = m.values || {};
  return [v.points ? `${num(v.points)} points` : v.points_x ? `${v.points_x} times the points` : "",
    v.seconds ? `${v.seconds} seconds` : "",
    v.shots_off ? many(words(v.shots_off).length, "shot off", "shots off") : "",
    v.shots_add ? many(words(v.shots_add).length, "extra shot", "extra shots") : ""].filter(Boolean).join(", ");
}

// The one picked, forgotten when another card is selected or a custom mode is opened
export function useOwnPick(j) {
  const [name, setName] = useState("");
  useEffect(() => { setName(""); }, [j.label, j.open]);
  const row = (((j.own || {}).modes) || []).find((m) => m.name === name) || null;
  return { row, pick: setName };
}

export function OwnModes({ j, own }) {
  const st = j.own;
  const [q, setQ] = useState("");
  if (!st) return null;
  const rows = st.modes || [];
  const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = rows.filter((m) => terms.every((t) => `${m.label} ${m.name} ${m.also || ""}`.toLowerCase().includes(t)));
  return html`<section class="card jjpm-own">
    <div class="hd"><span class="h2">The game's own modes</span>${st.changed ? html`<span class="muted small">${st.changed} changed</span>` : null}</div>
    <div class="bd">
      ${st.why_not ? html`<div class="small muted">These can't be changed: ${st.why_not}.</div>` : html`
        ${rows.length > 8 ? html`<div class="field sm jjpm-own-find"><input value=${q} placeholder=${`Search ${rows.length} modes`} spellcheck="false"
          onInput=${(e) => setQ(e.target.value)} /></div>` : null}
        <div class="jjpm-own-list">
          ${hits.map((m) => html`<div key=${m.name} data-mode=${m.name} onClick=${() => own.pick(m.name)}
            class=${cx("jjpm-mode jjpm-own-row", own.row && own.row.name === m.name && "on", m.file && "changed")}>
            <div class="ellip jjpm-own-name">${m.label}</div>
            <div class="small muted ellip">${m.gone ? "Not in this game" : changes(m) || "As the game has it"}</div></div>`)}
          ${hits.length ? null : html`<div class="small muted">No mode matches.</div>`}
        </div>`}
    </div>
  </section>`;
}

const row = (key, label, body, note) => html`<div class="jjpm-row" data-key=${key}><span class="jjpm-lbl">${label}</span>
  <div class="jjpm-in">${body}${note ? html`<div class="small muted jjpm-own-note">${note}</div>` : null}</div></div>`;

function Points({ m, lim, put }) {
  const v = m.values || {};
  const kept = v.points ? "points" : v.points_x ? "points_x" : "";
  const [how, setHow] = useState(kept);
  useEffect(() => { setHow(kept); }, [kept]);
  const opts = [{ value: "", label: "The game's own" }];
  if (m.takes.includes("points_x")) opts.push({ value: "points_x", label: "Multiply the game's own" });
  if (m.takes.includes("points")) opts.push({ value: "points", label: "A set amount" });
  const choose = (k) => {
    setHow(k);
    if (!k && kept) put(kept, "");
    if (k === "points_x" && kept !== k) put(k, "2");      // a set amount waits for its number
  };
  return row("points", "Points", html`<div class="row" style="gap:8px">
      <${Select} sm value=${how} options=${opts} onChange=${choose} label="Points" />
      ${how === "points_x" ? html`<${Field} key="x" sm width=${90} value=${v.points_x || ""} inputCls="num" onCommit=${(x) => put("points_x", x)} />
        <span class="muted small">times</span>` : null}
      ${how === "points" ? html`<${Field} key="p" sm width=${150} value=${num(v.points)} placeholder="Type an amount" inputCls="num" onCommit=${(x) => put("points", x)} />
        <span class="muted small">points</span>` : null}
    </div>`,
    how === "points" ? `Every award this mode makes becomes this many points. ${num(lim.points)} at most.`
      : how === "points_x" ? "Every award this mode makes is multiplied by this. 0.5 is half." : "");
}

function ExtraShots({ m, j, lim, put, Pick }) {
  const list = words((m.values || {}).shots_add);
  const [sw, setSw] = useState("");
  const [shot, setShot] = useState("");
  const labels = Object.fromEntries((j.own.shots || []).map((s) => [s.name, s.label]));
  const add = () => { put("shots_add", list.concat([`${sw}:${shot}`]).join(" ")); setSw(""); setShot(""); };
  return row("shots_add", "Extra shots", html`
    ${list.map((p) => { const at = p.indexOf(":"); const s = p.slice(at + 1); return html`<div class="row jjpm-own-extra" key=${p}>
      <span class="small"><span class="mono">${p.slice(0, at)}</span> counts as ${labels[s] || s}</span>
      <button type="button" class="jjpm-x" aria-label="Take it out" ...${tip("Take it out")} onClick=${() => put("shots_add", list.filter((x) => x !== p).join(" "))}>×</button></div>`; })}
    ${list.length >= lim.list ? null : html`<div class="row wrap jjpm-own-add">
      <span class="small muted">Switch</span><${Pick} k="own_switch" value=${sw} names=${(j.names || {}).switches || []} onSet=${setSw} title="Pick the switch that scores the shot" />
      <span class="small muted">counts as</span><${Pick} k="own_shot" value=${shot} names=${m.shots} onSet=${setShot} title="Pick the shot it makes" />
      <${Button} size="xs" icon="plus" disabled=${!sw || !shot} onClick=${add}>Add<//></div>`}`,
    "Hitting the switch makes the shot in this mode too.");
}

export function OwnEditor({ j, own, ns, Pick }) {
  const m = own.row;
  const box = useRef(null);
  useEffect(() => { if (box.current) box.current.scrollIntoView({ block: "nearest" }); }, [m && m.name]);   // picked low in the list
  if (!m) return null;
  const lim = j.own.limits || {};
  const put = (k, v) => call(`modes.${ns}_own_set`, m.name, k, v);
  const v = m.values || {};
  const has = (k) => m.takes.includes(k);
  return html`<section class="card jjpm-editor jjpm-own-editor" ref=${box} key=${m.name}>
    <div class="hd"><span class="h2">${m.label}</span><span class="muted small">one of the game's own modes</span><span class="sp"></span>
      <${Button} size="xs" kind="ghost" onClick=${() => own.pick("")}>Close<//></div>
    <div class="bd">
      ${m.gone ? html`<div class="small">This game has no mode called <span class="mono">${m.name}</span>, but the file <span class="mono">${m.file}</span> changes it. Put it back to remove the file.</div>` : null}
      ${has("points") || has("points_x") ? html`<${Points} m=${m} lim=${lim} put=${put} />` : null}
      ${has("seconds") ? row("seconds", "Time", html`<div class="row" style="gap:8px"><${Field} sm width=${90} value=${v.seconds || ""} placeholder="Game's" inputCls="num"
        onCommit=${(x) => put("seconds", x)} /><span class="muted small">seconds</span></div>`, "How long the mode runs. Empty keeps the game's own time.") : null}
      ${has("shots_off") ? row("shots_off", "Shots that don't count", html`<${Pick} k="own_off" value=${v.shots_off || ""} names=${m.shots} multi=${true}
        title="Pick the shots this mode ignores" onSet=${(x) => put("shots_off", x)} />`, "The mode ignores these shots. The rest of the game still sees them.") : null}
      ${has("shots_add") ? html`<${ExtraShots} m=${m} j=${j} lim=${lim} put=${put} Pick=${Pick} />` : null}
      <div class="row wrap" style="gap:10px;margin-top:12px">
        <${Button} size="sm" icon="undo" disabled=${!m.file} onClick=${() => call(`modes.${ns}_own_reset`, m.name)}>Put back to the game's own<//>
        <span class="small muted">${m.file ? html`Saved in <span class="mono">${m.file}</span>` : "Nothing changed yet"}</span>
      </div>
    </div>
  </section>`;
}
