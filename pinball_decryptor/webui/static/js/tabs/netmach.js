// The Networked machines tab (Simon, 2026-12-12: "show a list of available compatible machines on the user's
// network, let them choose a machine and then show a mockup of the boot screen of the machine along with details
// about what each item is and the space it takes. Show the capacity of the SD card, what the machine is and so on").
// The Python half is webui/tabs/netmach.py; the machine is read by core/machine_survey.py (read only).
import { html, useState, PageHead, Card, Button, Field, Note, Progress, Spinner, Empty, Icon, Chip, tip, call, cx, mediaUrl }
  from "../core/ui.js";
import { useNs } from "../core/store.js";

export const css = true;
const NS = "netmach";

const hex = (colors, k, dflt) => "#" + String((colors || {})[k] || dflt || "000000").replace(/^#/, "");

// one colour per partition, the same in the bar and its list
const PART_COLOURS = { 1: "#8a6fd1", 2: "#4f8fd6", 3: "#e8a33d", 5: "#5fb37a", 6: "#9a9fa6", 7: "#d4677f" };
const partColour = (n) => PART_COLOURS[n] || "#6d7681";

// ------------------------------------------------------------------ the machine list
// Simon (2026-12-13): "The machine at .97 is actually a Premium" - the card can't say, so any row can be renamed
function NameEdit({ address, value, onDone }) {
  return html`<${Field} sm value=${value} placeholder="Your name for it (empty = PAD's)" autoFocus selectAll maxLength=${60}
    onChange=${() => {}} onCommit=${(v) => { call("netmach.rename", address, v); onDone(); }} />`;
}

function RenameBtn({ onClick, renamed }) {
  return html`<button type="button" class="nm-ren" onClick=${(e) => { e.stopPropagation(); onClick(); }}
    ...${tip(renamed ? "Rename it (an empty name puts PAD's back)" : "Give it your own name")}><${Icon} name="edit" /></button>`;
}

function MachineRow({ m, busy }) {
  const [edit, setEdit] = useState(false);
  const light = m.online === true ? "on" : m.online === false ? "off" : "unknown";
  const said = { head: m.title, lines: [m.renamed ? "Runs " + m.game : "", m.online === true ? "Answering now"
    : m.online === false ? "Not answering now" : "Checking…"].filter(Boolean) };
  if (edit) {
    return html`<div class="nm-mrow sel"><span class=${"nm-light " + light}></span>
      <${NameEdit} address=${m.address} value=${m.renamed ? m.title : ""} onDone=${() => setEdit(false)} />
      <span class="nm-maddr mono small muted">${m.address}</span></div>`;
  }
  return html`<div role="button" tabindex="0" class=${cx("nm-mrow", m.picked && "sel", busy && "busy")}
      onClick=${() => !busy && call("netmach.pick", m.address)}
      onKeyDown=${(e) => { if ((e.key === "Enter" || e.key === " ") && !busy) call("netmach.pick", m.address); }} ...${tip(said)}>
    <span class=${"nm-light " + light}></span>
    <span class="nm-mname ellip">${m.title}${m.renamed ? html` <span class="muted small">${m.game}</span>` : null}</span>
    <span class="nm-maddr mono small muted">${m.address}</span>
    <${RenameBtn} renamed=${m.renamed} onClick=${() => setEdit(true)} />
  </div>`;
}

function StockRow({ r }) {
  const [edit, setEdit] = useState(false);
  const lines = [r.renamed ? r.label : "", r.missing ? "Not seen in the last look (last seen " + r.last + "). It may be switched off." : "",
    r.why, r.note, r.maker ? "Network card: " + r.maker : "", r.name ? "Its name on the network: " + r.name : ""].filter(Boolean);
  return html`<div class=${cx("nm-mrow nm-stock", !r.sure && "maybe", r.missing && "gone")} ...${tip({ head: r.title, lines })}>
    <span class=${"nm-light " + (r.missing ? "unknown" : r.sure ? "stock" : "maybe")}></span>
    ${edit ? html`<${NameEdit} address=${r.address} value=${r.renamed ? r.title : ""} onDone=${() => setEdit(false)} />`
      : html`<span class="nm-mname ellip">${r.title}${r.renamed ? html` <span class="muted small">${r.label}</span>` : null}</span>`}
    <span class="nm-maddr mono small muted">${r.address}</span>
    ${edit ? html`<span></span>` : html`<${RenameBtn} renamed=${r.renamed} onClick=${() => setEdit(true)} />`}
  </div>`;
}

function Machines({ s }) {
  const rows = s.machines || [];
  const stock = s.stock || [];
  const scanBtn = s.scanning
    ? html`<${Button} size="sm" onClick=${() => call("netmach.stop_scan")}>Stop<//>`
    : html`<${Button} size="sm" kind="primary" icon="search" disabled=${s.looking} onClick=${() => call("netmach.scan")}
        title="Look over your network for pinball machines">Scan<//>`;
  return html`<${Card} cls="nm-machines" title="Machines" extra=${scanBtn}>
    <div class="nm-sec small muted">PAD can read these</div>
    ${rows.length ? html`<div class="nm-mlist">${rows.map((m) => html`<${MachineRow} key=${m.address} m=${m} busy=${s.reading} />`)}</div>`
      : html`<div class="small muted">None yet. A machine shows here once its card has remote access set up from this computer (Network tab).</div>`}
    ${s.scanning ? html`<${Progress} pct=${s.scan_pct} />` : null}
    ${s.scan_note ? html`<div class=${cx("small", s.scan_kind === "err" ? "err-ink" : s.scan_kind === "ok" ? "ok-ink" : "muted")}>${s.scan_note}</div>` : null}
    <div class="nm-sec small muted" ...${tip("Machines PAD recognises by the name they give themselves or by their network card's maker. Their code is stock, so their cards can't be read over the network.")}>
      Other pinball machines${s.looking ? html` <${Spinner} />` : null}</div>
    ${stock.length ? html`<div class="nm-mlist">${stock.map((r) => html`<${StockRow} key=${r.address} r=${r} />`)}</div>`
      : html`<div class="small muted">${s.looking ? "Looking…" : "None seen."}</div>`}
  <//>`;
}

// ------------------------------------------------------------------ the router and the rest of the network
function RouterCard({ r }) {
  if (!r) return null;
  const kv = [
    ["Maker", r.maker],
    ["Model", r.model],
    ["Software", r.firmware],
    ["Name", r.name],
    ["Address", r.address],
    ["This computer", r.this_pc],
    ["Devices seen", r.devices ? String(r.devices) : ""],
    ["Network card", r.card_maker],
  ].filter(([, v]) => v);
  return html`<${Card} cls="nm-router" title="Router"
      extra=${r.admin ? html`<a class="small" href=${r.admin} target="_blank" rel="noopener"
        ...${tip("Opens the router's own settings page in your browser. Its login is the router's own.")}>Settings page</a>` : null}>
    <div class="kv small">${kv.map(([k, v]) => html`<span class="k">${k}</span><span class=${k === "Address" ? "mono" : ""}>${v}</span>`)}
      ${r.services && r.services.length ? html`<span class="k">Offers</span><span>${r.services.join(", ")}</span>` : null}
    </div>
  <//>`;
}

function Devices({ s }) {
  const d = s.devices || [];
  if (!d.length) return null;
  return html`<${Card} cls="nm-devs" title=${"Other devices (" + d.length + ")"}
      extra=${html`<${Button} size="sm" icon="refresh" disabled=${s.looking || s.scanning} onClick=${() => call("netmach.look")}
        title="Look over the network again">Look again<//>`}>
    <details class="small"><summary class="muted">Everything else this computer can see${s.looked ? ", at " + s.looked : ""}</summary>
      <div class="nm-dlist">${d.map((x) => html`<div class="nm-dev" key=${x.address}>
        <span class="mono muted">${x.address}</span><span class="ellip" ...${tip(x.name && x.label !== x.name ? x.name : "")}>${x.label}</span>
        <span class="muted ellip">${x.maker && x.maker !== x.label ? x.maker : ""}</span></div>`)}</div>
    </details>
  <//>`;
}

// ------------------------------------------------------------------ the boot screen mockup
function BootScreen({ v }) {
  const menu = v.menu;
  if (!menu) {
    return html`<div class="nm-screen nm-plain"><div class="nm-plain-in">
      <div class="nm-plain-t">${v.game}</div>
      <div class="nm-plain-s">${v.kind === "game" ? "No boot menu: the machine starts straight into this game." : ""}</div>
    </div></div>`;
  }
  const col = (k) => hex(menu.colors, k, k === "background" ? "0b0e13" : "cccccc");
  const items = menu.items || [];
  const hl = Math.max(0, Math.min(items.length - 1, Number(menu.hl) || 0));
  // the selector shows three cards a page from five on (a carousel), with a counter
  const many = items.length >= 5;
  const page = many ? Math.floor(hl / 3) : 0;
  const shown = many ? items.slice(page * 3, page * 3 + 3) : items;
  const t = Number(menu.timeout);
  const first = items[hl];
  return html`<div class="nm-screen" style=${`background:${col("background")}`}>
    <div class="nm-sk-head" style=${`color:${col("heading")}`}>${menu.heading || " "}</div>
    <div class="nm-sk-cards" style=${`grid-template-columns:repeat(${Math.max(1, shown.length)},minmax(0,24cqi))`}>
      ${shown.map((it) => {
        const on = it.i === hl;
        return html`<div class="nm-sk-card" key=${it.i}
            style=${`background:${col(on ? "card_hl" : "card")};border-color:${col(on ? "frame_hl" : "frame")}`}
            ...${tip({ head: it.title + (it.sub ? " " + it.sub : ""), lines: [it.what, "Takes " + it.size] })}>
          ${it.art ? html`<img class="nm-sk-art" src=${mediaUrl(it.art)} alt="" draggable="false" />`
            : html`<span class="nm-sk-noart" style=${`color:${col(on ? "label_hl" : "label")}`}>${it.kind === "testcard" ? "TEST" : "IMAGE " + (it.i + 1)}</span>`}
          <span class="t" style=${`color:${col(on ? "title_hl" : "title")}`}>${it.title}</span>
          ${it.sub ? html`<span class="s" style=${`color:${col(on ? "subtitle_hl" : "subtitle")}`}>${it.sub}</span>` : null}
        </div>`;
      })}
    </div>
    <div class="nm-sk-foot" style=${`color:${col("footer")}`}>
      ${many ? html`<span>${"<  " + (hl + 1) + " / " + items.length + "  >"}</span>` : null}
      <span>LEFT / RIGHT FLIPPER: choose    START: boot</span>
      ${t > 0 && first ? html`<span style=${`color:${col("countdown")}`}>${first.title} in ${t}</span>` : null}
    </div>
    <span class="nm-sk-tag">mockup</span>
  </div>`;
}

function ItemRow({ it, n }) {
  const [open, setOpen] = useState(false);
  const more = (it.parts && it.parts.length) || (it.tests && it.tests.length);
  return html`<div class="nm-item">
    <div class="nm-irow">
      <span class="nm-inum">${n}</span>
      <div class="nm-ititle">
        <div class="nm-iline">
          <span class="ellip" ...${tip(it.title + (it.sub ? " " + it.sub : ""))}><b>${it.title}</b>${it.sub ? html` <span class="muted">${it.sub}</span>` : null}</span>
          ${it.running ? html`<${Chip} sm kind="ok" title="The machine is running this one now">Running now<//>` : null}
          ${it.last && !it.running ? html`<${Chip} sm title="The machine's last pick: the menu highlights it">Last played<//>` : null}
          ${it.default ? html`<${Chip} sm title="Highlighted when the machine has no last pick">Default<//>` : null}
        </div>
        <div class="small muted ellip" ...${tip(it.what + ". Kept on " + it.where + ".")}>${it.what} · ${it.where}</div>
      </div>
      <span class="nm-isize" ...${tip(it.pct ? it.pct.toFixed(1) + "% of the SD card" : "")}>${it.size}</span>
      <span class="nm-ishare" ...${tip(it.pct ? it.pct.toFixed(1) + "% of the SD card" : "")}><i style=${`width:${Math.min(100, Math.max(it.pct ? 2 : 0, it.pct))}%`}></i></span>
      ${more ? html`<${Button} size="sm" onClick=${() => setOpen(!open)} title=${open ? "Hide what it holds" : "Show what it holds"}>${open ? "Less" : "More"}<//>` : html`<span></span>`}
    </div>
    ${open ? html`<div class="nm-idetail small">
      ${(it.parts || []).map((f) => html`<div class="nm-fold" key=${f.name}><span class="mono">${f.name}</span><span>${f.size}</span><span class="muted">${f.what}</span></div>`)}
      ${(it.tests || []).map((t, i) => html`<div class="nm-fold" key=${i}><span>${t.kind}</span><span></span><span class="muted ellip">${t.label}</span></div>`)}
    </div>` : null}
  </div>`;
}

function BootCard({ v }) {
  const menu = v.menu;
  return html`<${Card} cls="nm-boot" title="Boot screen" sub=${menu ? "a mockup drawn from the machine's own menu list" : ""}>
    <${BootScreen} v=${v} />
    ${menu ? html`
      <div class="nm-items">${menu.items.map((it, i) => html`<${ItemRow} key=${it.i} it=${it} n=${i + 1} />`)}</div>
      <div class="kv nm-kv small">${menu.settings.map(([k, w]) => html`<span class="k">${k}</span><span>${w}</span>`)}</div>` : null}
  <//>`;
}

// ------------------------------------------------------------------ the machine and its card
function MachineCard({ v }) {
  return html`<${Card} cls="nm-what" title="Machine">
    <div class="kv small">
      ${v.name ? html`<span class="k">Your name</span><span>${v.name}</span>` : null}
      <span class="k">Game</span><span ...${tip(v.game_dir ? "Its game folder: " + v.game_dir + ". Stern ships one code for the LE and the Premium, so the card can't say which of the two the machine is." : "")}>${v.game}</span>
      <span class="k">Platform</span><span>${v.platform}</span>
      <span class="k">Card</span><span>${v.kind_words}</span>
      <span class="k">Address</span><span class="mono">${v.address}</span>
      ${v.host ? html`<span class="k">Name</span><span class="mono">${v.host}</span>` : null}
      <span class="k">Read at</span><span>${v.read_at}</span>
    </div>
  <//>`;
}

function CardCard({ v }) {
  const c = v.card;
  const parts = (v.parts || []).filter((p) => p.n !== 4);
  // the bar in the card's own order (a multi-boot card's partition 7 sits before 5 and 6)
  const onCard = [...parts].sort((a, b) => a.start - b.start);
  const maker = c.maker || (c.maker_id ? "Maker id " + c.maker_id : "");
  return html`<${Card} cls="nm-sd" title="SD card" extra=${html`<span class="nm-cap">${c.size}</span>`}>
    <div class="kv small">
      <span class="k">Capacity</span><span>${c.size}${c.label ? html` <span class="muted">(sold as ${c.label})</span>` : null}</span>
      ${maker ? html`<span class="k">Maker</span><span>${maker}${c.name ? html` <span class="muted mono">${c.name}</span>` : null}</span>` : null}
      ${c.date ? html`<span class="k">Made</span><span>${c.date}</span>` : null}
      ${c.unused ? html`<span class="k">Not partitioned</span><span>${c.unused}</span>` : null}
    </div>
    <div class="nm-bar" aria-label="The SD card's partitions">
      ${onCard.map((p) => html`<span key=${p.n} class="nm-seg" style=${`flex-grow:${Math.max(p.pct, 0.6)};--c:${partColour(p.n)}`}
          ...${tip({ head: `Partition ${p.n}: ${p.role}, ${p.size}`, lines: [p.what, p.used ? `${p.used} used, ${p.free} free` : ""] })}>
        ${p.used_pct != null ? html`<i style=${`width:${p.used_pct}%`}></i>` : null}</span>`)}
    </div>
    <div class="nm-parts small">
      ${parts.map((p) => html`<div class="nm-part" key=${p.n}>
        <span class="nm-swatch" style=${`background:${partColour(p.n)}`}></span>
        <span class="nm-pn">p${p.n}</span>
        <span class="ellip" ...${tip(p.what)}>${p.role}${p.game ? html` <span class="muted">· ${p.game}</span>` : null}</span>
        <span class="nm-psize">${p.size}</span>
        <span class="muted nm-pused">${p.used ? p.used + " used" : ""}</span>
      </div>`)}
    </div>
    ${(v.disks || []).length ? html`<div class="nm-sub small">
      <div class="k">Other storage</div>
      ${v.disks.map((d) => html`<div class="nm-part" key=${d.name}><span class="nm-swatch" style="background:#6d7681"></span>
        <span class="nm-pn"></span><span class="ellip" ...${tip("Device " + d.name)}>${d.mount || d.name}</span>
        <span class="nm-psize">${d.size}</span><span class="muted nm-pused">${d.used ? d.used + " used" : ""}</span></div>`)}
    </div>` : null}
  <//>`;
}

export default function NetMachinesTab() {
  const s = useNs(NS);
  const v = s.view;
  return html`<div class="page nm-page">
    <${PageHead} title="Networked machines" sub=${s.intro}>
      ${s.picked ? html`<${Button} icon="refresh" disabled=${s.reading} onClick=${() => call("netmach.refresh")}
        title="Read the machine again">Read again<//>` : null}
    <//>
    <div class="nm-grid">
      <div class="nm-left">
        <${Machines} s=${s} />
        ${v ? html`<${MachineCard} v=${v} /><${CardCard} v=${v} />` : null}
        <${RouterCard} r=${s.router} />
        <${Devices} s=${s} />
      </div>
      <div class="nm-right">
        ${s.reading ? html`<div class="row nm-reading"><${Spinner} /><span>${s.read_note}</span></div>` : null}
        ${!s.reading && s.read_kind === "err" ? html`<${Note} kind="err">${s.read_note}<//>` : null}
        ${v ? html`<${BootCard} v=${v} />` : !s.reading && s.read_kind !== "err"
          ? html`<${Empty} icon="online" title="Pick a machine">Its boot screen, what each game on its SD card is and the space each one takes show here.<//>` : null}
      </div>
    </div>
  </div>`;
}
