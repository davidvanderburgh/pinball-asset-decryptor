// My machines, Simon 2026-12-13 (after David pointed at My machines: "use the existing top tab ... add in the extra
// functionality we have rather than reinvent ... slide out panels like we do in scenes ... the boot screen replaces
// the details panel"; "naming a machine yourself should mark it as Confirmed").
//   MachSlide   - the slide-out on the right edge (as the Scenes tab's Color profiles bar): Details (the Remote
//                 panel) or Boot screen (the machine's SD card: shellx.msurvey, webui/shellx_netlook.py)
//   StockMachines - the pinball machines PAD can't read (shellx.netlook.stock)
//   NetPanel    - the router and every other device (shellx.netlook)
//   CardLine    - the line under a machine's name once its card has been read
import { html, Roll, useEffect, useLayoutEffect, useRef, useState, Icon, Button, Chip, Spinner, Seg, tip, cx, mediaUrl } from "./core/ui.js";
import { call } from "./core/rpc.js";
import { useNs } from "./core/store.js";
import { MoveList } from "./core/movelist.js";
import { Light } from "./core/lamp.js";
import { MachineHealth } from "./tabs/machine_health.js";

const hex = (colors, k, dflt) => "#" + String((colors || {})[k] || dflt || "000000").replace(/^#/, "");
const PART_COLOURS = { 1: "#8a6fd1", 2: "#4f8fd6", 3: "#e8a33d", 5: "#5fb37a", 6: "#9a9fa6", 7: "#d4677f" };
const partColour = (n) => PART_COLOURS[n] || "#6d7681";

// ------------------------------------------------------------------ the line on a machine's card
export function CardLine({ v }) {
  if (!v) return null;
  return html`<div class="md-cardline">
    <span class="muted small">${v.summary}</span>
    <span class="md-minibar" ...${tip("The SD card's partitions, in the card's own order. The darker part of each is what is used.")}>
      ${(v.bar || []).map((p) => html`<span key=${p.n} style=${`flex-grow:${Math.max(p.pct, 0.8)};--c:${partColour(p.n)}`}>
        <i style=${`width:${p.used_pct || 0}%`}></i></span>`)}
    </span>
  </div>`;
}

// ------------------------------------------------------------------ the boot screen mockup
function BootScreen({ v }) {
  const menu = v.menu;
  if (!menu) {
    return html`<div class="md-screen md-plain"><div>
      <div class="md-plain-t">${v.game}</div>
      <div class="md-plain-s">${v.kind === "game" ? "No boot menu: the machine starts straight into this game." : ""}</div>
    </div></div>`;
  }
  const col = (k) => hex(menu.colors, k, k === "background" ? "0b0e13" : "cccccc");
  const items = menu.items || [];
  const hl = Math.max(0, Math.min(items.length - 1, Number(menu.hl) || 0));
  const many = items.length >= 5;                   // the selector shows three a page from five on, with a counter
  const page = many ? Math.floor(hl / 3) : 0;
  const shown = many ? items.slice(page * 3, page * 3 + 3) : items;
  const t = Number(menu.timeout);
  const first = items[hl];
  return html`<div class="md-screen" style=${`background:${col("background")}`}>
    <div class="md-sk-head" style=${`color:${col("heading")}`}>${menu.heading || " "}</div>
    <div class="md-sk-cards" style=${`grid-template-columns:repeat(${Math.max(1, shown.length)},minmax(0,28cqi))`}>
      ${shown.map((it) => {
        const on = it.i === hl;
        return html`<div class="md-sk-card" key=${it.i}
            style=${`background:${col(on ? "card_hl" : "card")};border-color:${col(on ? "frame_hl" : "frame")}`}
            ...${tip({ head: it.title + (it.sub ? " " + it.sub : ""), lines: [it.what, "Takes " + it.size] })}>
          ${it.art ? html`<img class="md-sk-art" src=${mediaUrl(it.art)} alt="" draggable="false" />`
            : html`<span class="md-sk-noart" style=${`color:${col(on ? "label_hl" : "label")}`}>${it.kind === "testcard" ? "TEST" : "IMAGE " + (it.i + 1)}</span>`}
          <span class="t" style=${`color:${col(on ? "title_hl" : "title")}`}>${it.title}</span>
          ${it.sub ? html`<span class="s" style=${`color:${col(on ? "subtitle_hl" : "subtitle")}`}>${it.sub}</span>` : null}
        </div>`;
      })}
    </div>
    <div class="md-sk-foot" style=${`color:${col("footer")}`}>
      ${many ? html`<span>${"<  " + (hl + 1) + " / " + items.length + "  >"}</span>` : null}
      <span>LEFT / RIGHT FLIPPER: choose    START: boot</span>
      ${t > 0 && first ? html`<span style=${`color:${col("countdown")}`}>${first.title} in ${t}</span>` : null}
    </div>
    <span class="md-sk-tag">mockup</span>
  </div>`;
}

function Item({ it, n }) {
  const [open, setOpen] = useState(false);
  const more = (it.parts && it.parts.length) || (it.tests && it.tests.length);
  return html`<div class="md-item">
    <div class="md-irow">
      <span class="md-inum">${n}</span>
      <div class="md-ititle">
        <div class="md-iline">
          <span class="ellip" ...${tip(it.title + (it.sub ? " " + it.sub : ""))}><b>${it.title}</b>${it.sub ? html` <span class="muted">${it.sub}</span>` : null}</span>
          ${it.running ? html`<${Chip} sm kind="ok" title="The machine is running this one now">Running now<//>` : null}
          ${it.last && !it.running ? html`<${Chip} sm title="The machine's last pick: the menu highlights it">Last played<//>` : null}
          ${it.default ? html`<${Chip} sm title="Highlighted when the machine has no last pick">Default<//>` : null}
        </div>
        <div class="small muted ellip" ...${tip(it.what + ". Kept on " + it.where + ".")}>${it.what} · ${it.where}</div>
      </div>
      <span class="md-isize" ...${tip(it.pct ? it.pct.toFixed(1) + "% of the SD card" : "")}><${Roll}>${it.size}<//></span>
      <span class="md-ishare"><i style=${`width:${Math.min(100, Math.max(it.pct ? 2 : 0, it.pct))}%`}></i></span>
      ${more ? html`<${Button} size="sm" onClick=${() => setOpen(!open)} title=${open ? "Hide what it holds" : "Show what it holds"}>${open ? "Less" : "More"}<//>` : html`<span></span>`}
    </div>
    ${open ? html`<div class="md-idetail small">
      ${(it.parts || []).map((f) => html`<div class="md-fold" key=${f.name}><span class="mono">${f.name}</span><span>${f.size}</span><span class="muted">${f.what}</span></div>`)}
      ${(it.tests || []).map((t, i) => html`<div class="md-fold" key=${i}><span>${t.kind}</span><span></span><span class="muted ellip">${t.label}</span></div>`)}
    </div>` : null}
  </div>`;
}

function SdCard({ v }) {
  const c = v.card;
  const parts = (v.parts || []).filter((p) => p.n !== 4);
  const onCard = [...parts].sort((a, b) => a.start - b.start);
  const maker = c.maker || (c.maker_id ? "Maker id " + c.maker_id : "");
  return html`<div class="md-box">
    <div class="md-box-h"><${Roll}>SD card · ${c.size}${c.label ? " (sold as " + c.label + ")" : ""}<//></div>
    <div class="md-bar" aria-label="The SD card's partitions">
      ${onCard.map((p, i) => html`<span key=${p.n} class="md-seg" style=${`flex-grow:${Math.max(p.pct, 0.6)};--i:${i};--c:${partColour(p.n)}`}
          ...${tip({ head: `Partition ${p.n}: ${p.role}, ${p.size}`, lines: [p.what, p.used ? `${p.used} used, ${p.free} free` : ""] })}>
        ${p.used_pct != null ? html`<i style=${`width:${p.used_pct}%`}></i>` : null}</span>`)}
    </div>
    <div class="md-parts small">
      ${parts.map((p) => html`<div class="md-part" key=${p.n}>
        <span class="md-sw" style=${`background:${partColour(p.n)}`}></span><span class="md-pn">p${p.n}</span>
        <span class="ellip" ...${tip(p.what)}>${p.role}${p.game ? html` <span class="muted">· ${p.game}</span>` : null}</span>
        <span class="md-num"><${Roll}>${p.size}<//></span><span class="muted md-num"><${Roll}>${p.used ? p.used + " used" : ""}<//></span>
      </div>`)}
      ${(v.disks || []).map((d) => html`<div class="md-part" key=${d.name}><span class="md-sw" style="background:#6d7681"></span>
        <span class="md-pn"></span><span class="ellip" ...${tip("Another card or stick in the machine (" + d.name + ")")}>${d.mount || d.name}</span>
        <span class="md-num"><${Roll}>${d.size}<//></span><span class="muted md-num"><${Roll}>${d.used ? d.used + " used" : ""}<//></span></div>`)}
    </div>
    <div class="kv small md-kv">
      ${maker ? html`<span class="k">Maker</span><span>${maker}${c.name ? html` <span class="muted mono">${c.name}</span>` : null}</span>` : null}
      ${c.date ? html`<span class="k">Made</span><span>${c.date}</span>` : null}
      ${c.unused ? html`<span class="k">Not partitioned</span><span><${Roll}>${c.unused}<//></span>` : null}
    </div>
  </div>`;
}

function BootView({ address, sv, on }) {
  const v = (sv.views || {})[address];
  const reading = sv.reading === address;
  const note = (sv.notes || {})[address];
  useEffect(() => { if (!v && !reading && !note && on !== false) call("shellx.machines_read_card", address); }, [address]);
  return html`<div class="md-boot">
    <div class="row md-boot-bar">
      <span class="muted small grow">${reading ? html`<${Spinner} /> Reading the card…` : v ? "Read at " + v.read_at + ". Nothing on the machine is changed."
        : on === false ? "The machine is not answering right now." : ""}</span>
      <${Button} size="sm" icon="refresh" disabled=${reading || on === false} title="Read the machine's card again"
        onClick=${() => call("shellx.machines_read_card", address)}>Read again<//>
    </div>
    ${note && !reading ? html`<div class="small err-ink">${note}</div>` : null}
    ${v ? html`
      ${v.stern_update && v.stern_update.lines.length ? html`<div class="md-box"><div class="md-box-h">Stern update</div>
        ${v.stern_update.lines.map((l, i) => html`<div key=${i} class="small">${l}</div>`)}
        <div class="small"><a href="#" onClick=${(e) => { e.preventDefault(); call("shellx.getting_started_guide", "stern_updates"); }}>How Stern updates work on a card made with PAD</a></div></div>` : null}
      <${BootScreen} v=${v} />
      ${v.menu ? html`<div class="md-box"><div class="md-box-h">On the boot menu</div>
        ${v.menu.items.map((it, i) => html`<${Item} key=${it.i} it=${it} n=${i + 1} />`)}</div>` : null}
      <${SdCard} v=${v} />
      ${v.menu ? html`<div class="md-box"><div class="md-box-h">Boot menu settings</div>
        <div class="kv small md-kv">${v.menu.settings.map(([k, w]) => html`<span class="k">${k}</span><span>${w}</span>`)}</div></div>` : null}
      <div class="md-box"><div class="md-box-h">Machine</div><div class="kv small md-kv">
        <span class="k">Game</span><span ...${tip(v.game_dir ? "Its game folder: " + v.game_dir + ". Stern ships one code for the LE and the Premium, so the card can't say which of the two the machine is." : "")}>${v.game}</span>
        ${v.build ? html`<span class="k">Game code</span><span>${v.build}</span>` : null}
        <span class="k">Platform</span><span>${v.platform}</span>
        <span class="k">Card</span><span>${v.kind_words}</span>
        ${v.host ? html`<span class="k">Name</span><span class="mono">${v.host}</span>` : null}
      </div></div>` : null}
  </div>`;
}

// ------------------------------------------------------------------ the slide-out
// Simon (2026-12-13): "call them Onboard Image Information and Machine Details"
export const VIEWS = {
  boot: { icon: "sd", label: "Onboard Image Information", title: "What is on its SD card: the boot menu, each game and the space it takes, the partitions. Nothing on the machine changes." },
  details: { icon: "eye", label: "Machine Details", title: "The machine's screen, status, logs, backups, health and restart." },
  health: { icon: "wave", label: "Machine Health", title: "Watch the machine's switches and coils as the game plays, and how busy the machine is. Nothing on the machine changes, and it sends only while this is open." },
};

// the view to show of a machine that has only *views*: the last one picked may be another maker's
export const viewIn = (views, view) => (views.includes(view) ? view : "details");

// Simon (2026-12-13): "another callout tab with machine health on it" - the Network tab's Machine health page,
// following the slide-out's machine while it is shown; the machine stops sending when it is not
function HealthView({ address }) {
  const n = useNs("network");
  useEffect(() => {
    call("network.open_health", "machine", true);
    return () => call("network.close_health");
  }, [address]);
  return n.health_open ? html`<${MachineHealth} n=${n} inline=${true} />`
    : html`<div class="muted small"><${Spinner} /> Starting…</div>`;
}
const WIDTH_KEY = "pad.mach.slide.w";
export function slideWidth() {
  const w = Number(localStorage.getItem(WIDTH_KEY));
  return w >= 420 && w <= 1100 ? w : 600;
}

// Simon (2026-12-13): "the flyout/callout ... has to be really within the pop out and - as with scenes it is always
// there, just closed initially". It sits inside My machines' panel, on its right edge; the handle shows the machine it
// will open on (the last one picked, else the first that answers), and a drop-down in its header switches machine.
export function MachSlide({ target, shown, choices, view, sv, on, details, width, setWidth }) {
  const [bare, setBare] = useState(false);          // opened with no machine to show yet
  const open = !!target || (bare && !shown);
  const t = target || shown;
  const grip = (e) => {
    e.preventDefault();
    const x0 = e.clientX, w0 = width;
    const move = (ev) => setWidth(Math.max(420, Math.min(1100, w0 + (x0 - ev.clientX))));
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      localStorage.setItem(WIDTH_KEY, String(Math.round(document.querySelector(".md-slide")?.offsetWidth || w0))); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  // Simon (2026-12-13): a coloured tab for each view on the edge; picking the other one slides the panel shut and
  // out again with it (from a tab, the switch in the header or a machine's row alike)
  const [drawn, setDrawn] = useState(view);
  const [swapping, setSwapping] = useState(false);
  useEffect(() => {
    if (view === drawn) return undefined;
    if (!open) { setDrawn(view); return undefined; }
    setSwapping(true);
    const id = setTimeout(() => { setDrawn(view); setSwapping(false); }, 300);
    return () => clearTimeout(id);
  }, [view]);
  const views = t ? t.views : ["boot", "details", "health"];
  const v = viewIn(views, drawn), seen = viewIn(views, view);
  const close = () => { setBare(false); if (target) call("shellx.machines_remote", target.address, false); };
  const pick = (want) => {
    if (open && seen === want && !swapping) return close();
    if (t) return call("shellx.machines_remote", t.address, true, want);
    setBare(true);
  };
  const tabs = views.map((k) => html`<button type="button" key=${k}
      class=${cx("md-handle", "h-" + k, open && !swapping && v === k && "on")} onClick=${() => pick(k)}
      ...${tip(open && seen === k ? "Slide it away" : { head: VIEWS[k].label, lines: [VIEWS[k].title] })}>
    <span class="md-handle-txt">${VIEWS[k].label}</span></button>`);
  return html`<aside class=${cx("md-slide", open && !swapping && "open", "v-" + v)} style=${`--md-w:${width}px`} aria-hidden=${!open}>
    <div class="md-tabs">${tabs}</div>
    <div class="md-clip"><div class="md-panel">
      <div class="md-grip" onPointerDown=${grip} title="Drag for a wider or narrower panel"><span></span></div>
      ${t ? html`
        <div class="md-hd">
          <${Light} key=${t.address} on=${on} />
          ${choices && choices.length > 1 ? html`<select class="md-pick" value=${t.address} aria-label="Machine"
              onChange=${(e) => call("shellx.machines_remote", e.currentTarget.value, true, view)}>
              ${choices.map((c) => html`<option value=${c.value} selected=${c.value === t.address}>${c.label}</option>`)}</select>`
            : html`<span class="md-title ellip">${t.name}</span>`}
          <span class="small muted mono">${t.address}</span>
          <span class="grow"></span>
          <${Button} kind="ghost" icon="x" title="Slide it away (the machine stays on the list)" onClick=${close} />
        </div>
        ${views.length > 1 ? html`<div class="md-seg-row"><${Seg} value=${seen} options=${views.map((k) => ({ value: k, ...VIEWS[k] }))}
          onChange=${(k) => call("shellx.machines_remote", t.address, true, k)} /></div>` : null}
        <div class="md-body">${!target ? null : v === "boot" ? html`<${BootView} key=${t.address} address=${t.address} sv=${sv} on=${on} />` : v === "health" ? html`<${HealthView} address=${t.address} />` : details}</div>`
      : html`<div class="md-hd"><span class="md-title grow">Machine details</span><${Button} kind="ghost" icon="x" title="Slide it away" onClick=${close} /></div>
        <div class="md-body muted small">No machine to show yet. Search your network or add a machine from a file, then its details and its SD card show here.</div>`}
    </div></div>
  </aside>`;
}

// ------------------------------------------------------------------ the machines PAD can't read
function StockCard({ r }) {
  const lines = [r.confirmed && r.title !== r.label ? r.label : "", r.confirmed ? "Confirmed: you named it." : "",
    r.missing ? "Not seen in the last look (last seen " + r.last + "). It may be switched off." : "",
    r.why, r.note, r.maker ? "Network card: " + r.maker : "", r.name ? "Its name on the network: " + r.name : ""].filter(Boolean);
  const name = () => call("shellx.machines_name_stock", r.mac);
  return html`<div class=${cx("md-stock", !r.sure && "maybe", r.missing && "gone")} ...${tip({ head: r.title, lines })}>
    <div class="row" style="gap:7px;align-items:center;min-width:0">
      <span class=${cx("md-light", r.missing ? "gone" : r.sure ? "" : "maybe")}></span>
      <button type="button" class="md-sname ellip" onClick=${name}>${r.title}<${Icon} name="edit" /></button>
      <span class="grow"></span>
      ${r.confirmed ? html`<${Chip} sm kind="ok">Confirmed<//>` : null}
      ${r.mac && !r.confirmed ? html`<button type="button" class="md-x" onClick=${() => call("shellx.machines_not_a_machine", r.mac)}
        ...${tip("Not a pinball machine: take it off this list")}><${Icon} name="x" /></button>` : null}
    </div>
    <div class="small muted ellip">${r.confirmed && r.title !== r.label ? r.label + " · " : ""}<span class="mono">${r.address}</span>${r.missing ? " · not seen this time" : ""}</div>
    <div class="small muted md-why">${r.confirmed && !r.sure ? "You named it. " : ""}${r.why}</div>
  </div>`;
}

export function StockMachines({ nl }) {
  const rows = (nl && nl.stock) || [];
  const looking = useRef(false), arrive = looking.current;      // rows that come while the network is looked over were found
  useLayoutEffect(() => { looking.current = !!(nl && nl.looking); });
  return html`<section class="mach">
    <div class="row" style="align-items:flex-end;gap:10px">
      <div class="grow"><h2 class="h2" style="margin:0">Other pinball machines${nl && nl.looking ? html` <${Spinner} />` : null}</h2>
        <p class="dim small" style="margin:2px 0 0">Stock machines PAD recognizes on your network. PAD can't read their cards. Name one to confirm it.</p></div>
    </div>
    ${rows.length ? html`<${MoveList} class="md-stocks" arrive=${arrive}>${rows.map((r) => html`<${StockCard} key=${r.mac || r.address} r=${r} />`)}<//>`
      : html`<div class="muted small">${nl && nl.looking ? "Looking over your network…" : "None seen yet. Search my network looks for them."}</div>`}
  </section>`;
}

// ------------------------------------------------------------------ the router and every other device
export function NetPanel({ nl }) {
  const r = nl && nl.router;
  const d = (nl && nl.devices) || [];
  if (!r && !d.length) return null;
  const kv = r ? [["Maker", r.maker], ["Model", r.model], ["Software", r.firmware], ["Name", r.name], ["Address", r.address],
    ["This computer", r.this_pc], ["Network card", r.card_maker]].filter(([, v]) => v) : [];
  return html`<section class="mach">
    <div class="row" style="align-items:flex-end;gap:10px">
      <div class="grow"><h2 class="h2" style="margin:0">Your router and other devices</h2>
        <p class="dim small" style="margin:2px 0 0">${nl.count ? nl.count + " devices seen" : ""}${nl.looked ? ", at " + nl.looked : ""}.</p></div>
    </div>
    <div class="md-net">
      ${r ? html`<div class="md-box"><div class="row"><span class="md-box-h grow">Router</span>
          ${r.admin ? html`<a class="small" href=${r.admin} target="_blank" rel="noopener" ...${tip("Opens the router's own settings page in your browser. Its login is the router's own.")}>Settings page</a>` : null}</div>
        <div class="kv small md-kv">${kv.map(([k, v]) => html`<span class="k">${k}</span><span class=${k === "Address" ? "mono" : ""}>${v}</span>`)}
          ${r.services && r.services.length ? html`<span class="k">Offers</span><span>${r.services.join(", ")}</span>` : null}</div></div>` : null}
      ${d.length ? html`<div class="md-box"><details><summary class="small">Other devices (${d.length})</summary>
        <div class="md-devs">${d.map((x) => html`<div key=${x.address}><span class="mono muted">${x.address}</span>
          <span class="ellip" ...${tip(x.name && x.label !== x.name ? x.name : "")}>${x.label}</span>
          <span class="muted ellip">${x.maker && x.maker !== x.label ? x.maker : ""}</span></div>`)}</div>
      </details></div>` : null}
    </div>
  </section>`;
}
