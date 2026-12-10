// Service menu (JJP, PAD-2019): the game's CUSTOM CODE page as the machine will show it, and its rows edited. David:
// "Should we have a visual editor for the settings menu as a tab in JJP games like we do for spike2 games?"
// Python half: webui/tabs/jjpmenu.py (plugins/jjp/service_menu.py). The screen is drawn the way the game draws the
// page (Godfather 02.03 in the emulator): headings in yellow, rows under them, the value on the right in green (its
// default), and the help line beside the row picked.
import { html, useState, PageHead, Card, Button, Check, Field, Select, Note, Empty, Icon, call, cx } from "../core/ui.js";
import { useNs } from "../core/store.js";

export const css = true;

function Screen({ page, pick, setPick }) {
  const rows = [];
  page.sections.forEach((s, si) => {
    rows.push(html`<div class="jm-head">${s.heading}</div>`);
    s.rows.forEach((r, ri) => {
      const id = si + ":" + ri;
      const on = pick === id;
      rows.push(html`<div class=${cx("jm-row", on && "on")} onClick=${() => setPick(id)}>
        <span class="jm-label">${r.label}</span><span class="jm-val">${r.default}</span>
        <span class="jm-help">${on ? r.help : ""}</span></div>`);
    });
  });
  return html`<div class="jm-screen">
    <div class="jm-top"><div class="jm-icon"><${Icon} name="gear" /><span>CUSTOM<br />CODE</span></div>
      <div class="jm-title">${page.title}</div></div>
    <div class="jm-body">${rows.length ? rows : html`<div class="jm-empty">No rows: the game shows no CUSTOM CODE page.</div>`}</div>
    <div class="jm-foot"><span class="g">GREEN = default</span><span class="r">RED = changed</span>
      <span class="x">GRAY = disabled</span></div>
  </div>`;
}

function Count({ n, max }) {
  return html`<span class=${cx("jm-count", n > max && "bad")}>${n}/${max}</span>`;
}

function StockRows({ page, tips }) {
  return html`<${Card} title="Stock game" sub="Rows the app adds for the game itself">
    ${page.stock.map((r) => html`<div class="jm-stock">
      <${Check} checked=${r.on} label=${r.label} title=${tips.stock_on}
        onChange=${(v) => call("jjpmenu.set_stock", r.key, v, null)} />
      <span class="sp"></span>
      <span class="small muted">Default</span>
      <${Select} sm value=${r.default} options=${r.values} disabled=${!r.on} title=${tips.stock_default}
        onChange=${(v) => call("jjpmenu.set_stock", r.key, true, v)} />
      <div class="small muted jm-stock-help">${r.help}</div>
    </div>`)}
  <//>`;
}

function RowEditor({ m, r, n, page, tips }) {
  const set = (field) => (v) => call("jjpmenu.set_field", m.file, r.index, field, v);
  const fld = (field, value, extra = {}) => html`<${Field} sm value=${value} title=${tips[field]}
    onChange=${() => {}} onCommit=${set(field)} ...${extra} />`;
  return html`<div class=${cx("jm-edit", r.problem && "bad")}>
    <div class="jm-grid">
      <label class="small">Key</label>${fld("key", r.key, { mono: true, bad: !!r.problem && !r.key })}
      <label class="small">Name <${Count} n=${r.label.length} max=${page.label_max} /></label>${fld("label", r.label)}
      <label class="small">Choices</label>${fld("values", r.values_text, { placeholder: "Off, On   or   3-8   or   5-60 by 5" })}
      <label class="small">Default</label>
      ${r.values.length
        ? html`<${Select} sm value=${r.default} options=${r.values} title=${tips.default} onChange=${set("default")} />`
        : fld("default", r.default_text)}
      <label class="small">Help <${Count} n=${r.help.length} max=${page.help_max} /></label>${fld("help", r.help)}
    </div>
    <div class="jm-tools">
      <${Button} kind="ghost" size="sm" icon="up" title="Move this row up" disabled=${r.index === 0}
        onClick=${() => call("jjpmenu.move_row", m.file, r.index, -1)} />
      <${Button} kind="ghost" size="sm" icon="down" title="Move this row down" disabled=${r.index >= n - 1}
        onClick=${() => call("jjpmenu.move_row", m.file, r.index, 1)} />
      <${Button} kind="ghost" size="sm" icon="trash" title="Delete this row"
        onClick=${() => call("jjpmenu.delete_row", m.file, r.index)} />
    </div>
    ${r.problem ? html`<div class="jm-msg bad">${r.problem}. The machine leaves this row out.</div>` : null}
    ${r.warn ? html`<div class="jm-msg warn">${r.warn}</div>` : null}
  </div>`;
}

function ModeRows({ m, page, tips }) {
  const own = m.rows.filter((r) => r.source === "mode");
  const code = m.rows.filter((r) => r.source === "code");
  return html`<${Card} title=${m.heading} sub=${m.file}
    extra=${html`<${Button} size="sm" icon="plus" title="Adds a row to this mode, Off / On, Off by default."
      onClick=${() => call("jjpmenu.add_row", m.file)}>Add a row<//>`}>
    ${own.length ? own.map((r) => html`<${RowEditor} m=${m} r=${r} n=${own.length} page=${page} tips=${tips} />`)
      : html`<div class="small muted">No rows of its own.</div>`}
    ${code.map((r) => html`<div class="jm-code small"><b>${r.label}</b> <span class="muted">(${r.values.join(", ")};
      ${r.default} by default)</span> is set in the mode's code; edit it there.</div>`)}
  <//>`;
}

export default function JjpMenu() {
  const s = useNs("jjpmenu");
  const [pick, setPick] = useState("0:0");
  const page = s.page;
  const tips = s.tips || {};
  if (!s.label || !page) {
    return html`<div class="page jm-page"><${PageHead} title="Service menu" sub=${s.intro} />
      <${Empty} icon="list" title="No game picked">${s.none_why}<//>
      ${s.error ? html`<${Note} kind="error">${s.error}<//>` : null}</div>`;
  }
  return html`<div class="page jm-page">
    <${PageHead} title="Service menu" sub=${s.intro} />
    ${s.error ? html`<${Note} kind="error">${s.error}<//>` : null}
    <div class="cols c75">
      <div class="stack">
        <${Card} title="On the machine" sub=${page.where}
          extra=${html`<span class=${cx("small", page.rows > page.max_rows ? "jm-over" : "muted")}>
            ${page.rows} of ${page.max_rows} rows</span>`}>
          <${Screen} page=${page} pick=${pick} setPick=${setPick} />
          <div class="small muted">${s.label}. The operator changes these at the machine, and they keep their
            values when the machine is turned off. Taking the modes off the machine clears them.</div>
        <//>
      </div>
      <div class="stack">
        <${StockRows} page=${page} tips=${tips} />
        ${page.modes.length ? page.modes.map((m) => html`<${ModeRows} m=${m} page=${page} tips=${tips} />`)
          : html`<${Note}>Make a mode on the Modes tab to give it rows of its own.<//>`}
      </div>
    </div>
  </div>`;
}
