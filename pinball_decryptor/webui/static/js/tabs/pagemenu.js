// Service menu (PAD-2370) for Spooky, Pinball Brothers, Barrels of Fun, American Pinball, Dutch Pinball, Stern
// Spike 1, Chicago Gaming and Pedretti: the settings page our mode runtime draws, one row at a time as the machine shows it, and which rows are on it. The two
// flipper buttons under the screen work the preview only. Python half: webui/tabs/pagemenu.py (core/machine_page.py).
import { html, useState, PageHead, Card, Button, Check, Note, Empty, call, cx } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { Starting, hasStarting, startWords } from "../core/title_options.js";

export const css = true;

// the choices about the one picked, as Pinball Brothers' screen lists them
function around(values, at, n) {
  const lo = values.length <= n ? 0 : Math.max(0, Math.min(at - Math.floor(n / 2), values.length - n));
  return values.slice(lo, lo + n).map((v, i) => ({ v, on: lo + i === at }));
}

function Screen({ page, row, at }) {
  return html`<div class=${cx("pm-screen", page.choices ? "list" : "one", page.dots && "dots")}>
    <div class="pm-head">${row.heading}</div>
    <div class="pm-vals">${page.choices
      ? around(row.values, at, page.choices).map((x) => html`<div class=${cx("pm-val", x.on && "on")}>${x.v}</div>`)
      : html`<div class="pm-val on">${row.values[at]}</div>`}</div>
    <div class="pm-hint">${(row.hints ? [row.hints[at ? 1 : 0]] : page.hint).map((l) => html`<div>${l}</div>`)}</div>
  </div>`;
}

function Machine({ page }) {
  const [pick, setPick] = useState(0);
  const [moved, setMoved] = useState({});          // key -> [the start it was moved from, where it is]
  const rows = page.rows;
  if (!rows.length) {
    return html`<div class=${cx("pm-screen", page.dots && "dots")}><div class="pm-none">No rows yet. The machine shows no settings page until you tick one.</div></div>`;
  }
  const i = Math.min(pick, rows.length - 1);
  const row = rows[i];
  const m = moved[row.key];
  const at = m && m[0] === row.at && m[1] < row.values.length ? m[1] : row.at;   // a new start shows at once
  return html`<${Screen} page=${page} row=${row} at=${at} />
    <div class="pm-btns">
      <${Button} size="sm" title="Shows the next row, as the left flipper button does." onClick=${() => setPick((i + 1) % rows.length)}>Left flipper<//>
      <${Button} size="sm" title="Changes the value on this preview only, as the right flipper button does."
        onClick=${() => setMoved({ ...moved, [row.key]: [row.at, (at + 1) % row.values.length] })}>Right flipper<//>
      <span class="small muted">Try the page. Nothing here is saved.</span>
    </div>`;
}

function Row({ o }) {
  const put = (v) => call("pagemenu.set_option", o.key, v);
  return html`<div class=${"pm-row goto-row-" + o.key}>
    <${Check} checked=${o.on} wrap label=${o.rows} title=${o.does} onChange=${(v) => put(v ? o.ticked : "")} />
    ${o.on && hasStarting(o.key, o.look) ? html`<div class="pm-start"><span class="lbl">${startWords(o.key)}</span>
      <${Starting} k=${o.key} value=${o.value} quiet=${o.quiet} look=${o.look} put=${put} /></div>` : null}
    ${o.starts ? html`<div class="pm-start small muted">${o.starts} by default.</div>` : null}
    ${o.note ? html`<div class="pm-start small err-ink">${o.note}</div>` : null}
    ${o.problem ? html`<div class="pm-start small err-ink">title.cfg says "${o.value}": ${o.problem}. Pick a value here to fix it.</div>` : null}
  </div>`;
}

export default function PageMenu() {
  const s = useNs("pagemenu");
  const head = html`<${PageHead} title="Service menu" sub=${s.intro} />`;
  const error = s.error ? html`<${Note} kind="error">${s.error}<//>` : null;
  if (!s.label) {
    return html`<div class="page pm-page">${head}<${Empty} icon="list" title=${s.none_title}>${s.none_why}<//>${error}</div>`;
  }
  if (!s.page) {
    return html`<div class="page pm-page">${head}${error}
      ${s.error ? null : html`<${Empty} icon="list" title="This game has no settings page">Set the handicaps,
        difficulty and co-op play on the Play options tab, and they go on with the next update.<//>`}</div>`;
  }
  return html`<div class="page pm-page">${head}${error}
    <div class="cols c75">
      <div class="stack">
        <${Card} title="On the machine" sub="With no game on, hold both flipper buttons for 5 seconds.">
          <${Machine} key=${s.label} page=${s.page} />
          <div class="small muted">${s.until_card
            ? "Values the operator saves at the machine stay until you write the card again. A change counts from the next game."
            : "Values the operator saves at the machine stay, even if you change where a row starts here."}</div>
        <//>
      </div>
      <div class="stack">
        <${Card} title="Rows on the page" sub="Tick the ones the operator should have.">
          ${(s.options || []).filter((o) => o.rows).map((o) => html`<${Row} key=${o.key} o=${o} />`)}
        <//>
        ${s.page.more ? html`<${Card} title="Rows that come with your modes">
          <p class="pm-p"><b>Saved Progress</b> ${s.saved ? "is on the page. It lets the operator clear what your modes remember from game to game."
            : "appears when a mode made of blocks keeps a variable from game to game."}</p>
          <p class="pm-p"><b>Music Mode</b> and its loudness rows ${s.music > 1 ? `are on the page, for your ${s.music} music modes.`
            : "appear when the game has two or more music modes."}</p>
        <//>` : null}
      </div>
    </div>
  </div>`;
}
