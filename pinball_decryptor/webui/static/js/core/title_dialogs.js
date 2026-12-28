// The windows of the play options that need more than a pick (PAD-2496): what each handicap level does, the co-op awards
// and the co-op characters. Each edits the open title's title.cfg through *put* (one line) or *putAll* (several at once,
// {key: value}); core/title_options.py makes the rows and checks every value again.
import { html, useState, Modal, Button, Check, Field, Note, Select, cx } from "./ui.js";

const LEVELS = ["-3", "-2", "-1", "+1", "+2", "+3"];
const same = (a, b) => a.join(" ") === b.join(" ");
const Bad = ({ error }) => (error ? html`<${Note} kind="error">${error}<//>` : null);

function LevelsDialog({ levels, putAll, error, onClose }) {
  const changed = levels.some((r) => !same(r.values, r.stock));
  const set = (r, i, text) => {
    const n = parseInt(text, 10);
    if (Number.isNaN(n)) return;
    const v = Math.max(r.lo, Math.min(r.hi, n));
    putAll({ [r.key]: r.values.map((x, j) => (j === i ? v : x)).join(" ") });
  };
  return html`<${Modal} title="Handicap levels" icon="list" wide onClose=${onClose}
    footer=${html`<span class="grow"></span>
      <${Button} size="sm" kind="ghost" disabled=${!changed} onClick=${() => putAll(Object.fromEntries(levels.map((r) => [r.key, ""])))}
        title="Puts every level back to the app's own numbers.">Defaults<//>
      <${Button} onClick=${onClose}>Close<//>`}>
    <div class="small dim wrap">What each level gives a player. Level 0 always plays as made.</div>
    <${Bad} error=${error} />
    <div class="td-levels">
      <span></span>${LEVELS.map((l) => html`<b key=${l} class=${l[0] === "-" ? "warn-ink" : "ok-ink"}>${l}</b>`)}
      ${levels.map((r) => html`
        <span key=${r.key}>${r.name}</span>
        ${r.values.map((v, i) => html`<${Field} key=${r.key + i} sm type="number" min=${r.lo} max=${r.hi} step=${r.step} value=${String(v)}
          suffix=${r.unit} title=${`${r.name} at level ${LEVELS[i]}, ${r.lo} to ${r.hi}. The app's own is ${r.stock[i]}.`}
          cls=${cx(v !== r.stock[i] && "td-own")} onCommit=${(x) => set(r, i, x)} />`)}`)}
    </div>
    <div class="small dim wrap">Custom mode time: 120% makes a 20 second mode last 24. Modes that need several shots change the other way, so 120% also means 20% fewer shots.</div>
    ${levels.length > 1 ? html`<div class="small dim wrap">Game's own ball save: seconds added to the ball save at the start of each ball. Minus takes seconds off.</div>` : null}
  <//>`;
}

function AwardsDialog({ awards, put, error, onClose }) {
  const rows = awards.rows;
  const on = rows.filter((r) => r.on);
  const stock = rows.every((r) => r.on === r.stock_on && r.words === r.stock);
  // the words go in a list with commas and colons between its parts
  const save = (next) => put(next.every((r) => r.on === r.stock_on && (!r.on || r.words === r.stock)) ? "on"
    : next.filter((r) => r.on).map((r) => (r.words && r.words !== r.stock ? `${r.key}: ${r.words}` : r.key)).join(", "));
  const change = (key, part) => save(rows.map((r) => (r.key === key ? { ...r, ...part } : r)));
  return html`<${Modal} title="Co-op awards" icon="star" wide onClose=${onClose}
    footer=${html`<span class="grow"></span>
      <${Button} size="sm" kind="ghost" disabled=${stock} onClick=${() => put("on")}
        title="Ticks and names every award as the app first had it.">Defaults<//>
      <${Button} onClick=${onClose}>Close<//>`}>
    <div class="small dim wrap">The awards shown when a co-op or team game ends, in this order. An award nobody scored in is left out.</div>
    <${Bad} error=${error} />
    <div class="td-awards">${rows.map((r) => html`
      <${Check} key=${r.key} checked=${r.on} disabled=${r.on && on.length === 1} title=${`Counts ${r.counts}.`}
        onChange=${(v) => change(r.key, { on: v })} />
      <${Field} key=${r.key + "w"} value=${r.words} sm maxLength=${awards.max} disabled=${!r.on}
        title=${`The award's name on the machine. The app's own: ${r.stock}`}
        onCommit=${(v) => change(r.key, { words: v.replace(/[,:|#]/g, " ").replace(/\s+/g, " ").trim().toUpperCase() })} />
      <span key=${r.key + "c"} class="small dim wrap">${r.counts}</span>`)}
    </div>
  <//>`;
}

function CharactersDialog({ characters, putAll, error, onClose }) {
  const { rows, stock, abilities, max } = characters;
  const plain = (s) => s.replace(/[|#]/g, " ").replace(/\s+/g, " ").trim();
  const line = (r) => (r ? `${r.name} | ${r.ability} | ${r.line}` : "");
  const save = (next) => {
    const own = next.length !== stock.length || next.some((r, i) => line(r) !== line(stock[i]));
    putAll(Object.fromEntries(Array.from({ length: max }, (_, i) => [`character${i + 1}`, own ? line(next[i]) : ""])));
  };
  const change = (i, part) => save(rows.map((r, j) => (j === i ? { ...r, ...part } : r)));
  const add = () => {
    let n = rows.length + 1;
    while (rows.some((r) => r.name === `PLAYER ${n}`)) n += 1;
    save([...rows, { name: `PLAYER ${n}`, ability: "none", line: "" }]);
  };
  const does = (r) => (abilities.find((a) => a.value === r.ability) || { does: "" }).does;
  return html`<${Modal} title="Co-op characters" icon="star" wide onClose=${onClose}
    footer=${html`<${Button} size="sm" icon="plus" disabled=${rows.length >= max} onClick=${add}
        title=${rows.length >= max ? `${max} characters at most.` : "Adds a character to the list."}>Add<//>
      <span class="grow"></span>
      <${Button} size="sm" kind="ghost" disabled=${rows.length === stock.length && rows.every((r, i) => line(r) === line(stock[i]))}
        onClick=${() => save(stock)} title="Puts the app's own four characters back.">Defaults<//>
      <${Button} onClick=${onClose}>Close<//>`}>
    <div class="small dim wrap">The players pick from this list with the flipper buttons at their first ball. Two players can't pick the same one, so have at least four for a 4-player game.</div>
    <${Bad} error=${error} />
    <div class="td-chars">
      <b class="small">Name</b><b class="small">Ability</b><b class="small">Words under the name</b><span></span>
      ${rows.map((r, i) => html`
        <${Field} key=${"n" + i} sm value=${r.name} maxLength=${characters.name_max} title="The name on the machine."
          onCommit=${(v) => (plain(v) ? change(i, { name: plain(v).toUpperCase() }) : save(rows))} />
        <${Select} key=${"a" + i} sm value=${r.ability} title=${`What this character does: ${does(r)}.`} options=${abilities}
          onChange=${(v) => change(i, { ability: v })} />
        <${Field} key=${"l" + i} sm value=${r.line} maxLength=${characters.line_max} title="A few words that tell the player what this character does."
          onCommit=${(v) => change(i, { line: plain(v) })} />
        <${Button} key=${"x" + i} size="xs" kind="ghost" icon="x" disabled=${rows.length === 1} label="Remove" title="Removes this character."
          onClick=${() => save(rows.filter((_, j) => j !== i))} />
        <span key=${"d" + i} class="td-does small dim">${does(r)}</span>`)}
    </div>
  <//>`;
}

const WINDOWS = {
  handicap: ["Levels...", "Sets how much each handicap level changes the time, the shots and the ball save.", LevelsDialog],
  awards: ["Awards...", "Picks the awards and names them.", AwardsDialog],
  characters: ["Characters...", "Names the characters and picks what each one does.", CharactersDialog],
};

// The button that opens an option's window; nothing for an option without one.
export function MoreButton({ o, put, putAll, error }) {
  const [open, setOpen] = useState(false);
  const w = WINDOWS[o.key];
  if (!w || !o[o.key === "handicap" ? "levels" : o.key]) return null;
  return html`<${Button} size="sm" icon="list" onClick=${() => setOpen(true)} title=${w[1]}>${w[0]}<//>
    ${open ? html`<${w[2]} levels=${o.levels} awards=${o.awards} characters=${o.characters} put=${put} putAll=${putAll}
      error=${error} onClose=${() => setOpen(false)} />` : null}`;
}
