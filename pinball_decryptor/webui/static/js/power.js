// PAD-2601: a machine on a smart plug, on My machines - its On / Off button, its line of small print, the machines
// added by name only, and the window its plug and schedule are set up in. The Python half is webui/power_host.py.
import { html, useEffect, useState, Button, Check, Field, Icon, Modal, Select, cx, openMenu, tip } from "./core/ui.js";
import { call } from "./core/rpc.js";
import { openDialog, registerDialog } from "./core/dialogs.js";
import { MoveList } from "./core/movelist.js";
import { ServiceChip, serviceMenu } from "./machine_service.js";

const lang = () => document.documentElement.lang || undefined;
const DAYS = [0, 1, 2, 3, 4, 5, 6];
// 2024-01-01 was a Monday
const dayName = (d, weekday) => new Date(2024, 0, 1 + d).toLocaleDateString(lang(), { weekday });
const timeOf = (s) => new Date(s * 1000).toLocaleString(lang(), { weekday: "short", hour: "2-digit", minute: "2-digit" });
const WINDOW = "Smart plug and schedule…";
const setUp = (key) => openDialog("power", { id: key });

const TIPS = {
  on: { head: "Switch off", lines: ["Cuts the machine's power at its smart plug, like its own power switch.", "PAD won't do it while a game is being played or a card is being written."] },
  off: { head: "Switch on", lines: ["Turns the machine's smart plug on. Leave the machine's own power switch on, so it starts by itself."] },
  unknown: (v) => ({ head: "Power", lines: [v.why || "PAD is asking the plug whether it is on.", "You can still try to switch it."] }),
};

export function PowerButton({ v }) {
  if (!v || !v.plug) return null;
  const turn = (on) => call("shellx.power_turn", v.key, on);
  if (v.going) return html`<${Button} size="sm" cls="mach-power" busy=${true} disabled=${true}>${v.going === "on" ? "Switching on…" : "Switching off…"}<//>`;
  if (v.asking) return html`<${Button} size="sm" cls="mach-power" busy=${true} disabled=${true}>Checking…<//>`;
  if (v.on === null) {
    return html`<${Button} size="sm" cls="mach-power" icon="power" iconRight="down" title=${TIPS.unknown(v)} onClick=${(e) => openMenu(e.currentTarget, [
      { label: "Switch on", icon: "power", onClick: () => turn(true) },
      { label: "Switch off", icon: "power", onClick: () => turn(false) },
    ])}>Power<//>`;
  }
  return html`<${Button} size="sm" cls=${cx("mach-power", v.on && "is-on")} icon="power" title=${v.on ? TIPS.on : TIPS.off}
    onClick=${() => turn(!v.on)}>${v.on ? "Switch off" : "Switch on"}<//>`;
}

export function PowerLine({ v }) {
  if (!v || !v.plug) return null;
  const now = v.why ? html`<span class="err-ink" ...${tip(v.why)}>Plug not answering</span>`
    : v.on === null ? null : html`<span>${v.on ? "Plug on" : "Plug off"}</span>`;
  const next = v.waiting ? html`<span class="warn-ink" ...${tip(v.waiting)}>waiting to go off</span>`
    : v.next ? html`<span>${v.next[1] ? `goes on ${timeOf(v.next[0])}` : `goes off ${timeOf(v.next[0])}`}</span>` : null;
  if (!now && !next) return null;
  return html`<div class="muted small mach-plug">${now}${now && next ? " · " : null}${next}</div>`;
}

export const powerMenu = (key) => [{ label: WINDOW, icon: "power", onClick: () => setUp(key) }];

export async function addByName() {
  const key = await call("shellx.power_add");
  if (key) setUp(key);
}

export function OwnMachines({ power, due = {} }) {
  const own = ((power && power.own) || []).map((k) => power.machines[k]).filter(Boolean);
  if (!own.length) return null;
  return html`<section class="mach">
    <div><h2 class="h2" style="margin:0">Machines added by name</h2><p class="dim small" style="margin:2px 0 0">PAD switches these on and off with a smart plug and keeps their service log. It has no card or network address for them.</p></div>
    <${MoveList} class="mach-list">${own.map((v) => html`<div class="mach-item" key=${v.key} data-power=${v.key}><div class="mach-row">
      <span class="sx-logo mach-ic" aria-hidden="true"><${Icon} name="power" /></span>
      <div class="stack grow" style="gap:2px;min-width:0"><div class="row wrap" style="gap:4px 10px;align-items:baseline"><span class="t notr">${v.name}</span>
          <${ServiceChip} v=${due[v.key]} id=${v.key} /></div>
        ${v.plug ? html`<${PowerLine} v=${v} />` : html`<span class="muted small">no smart plug yet</span>`}</div>
      <div class="row mach-acts">
        ${v.plug ? html`<${PowerButton} v=${v} />` : html`<${Button} size="sm" icon="power" onClick=${() => setUp(v.key)}>${WINDOW}<//>`}
        <${Button} size="sm" kind="ghost" icon="more" title="More" onClick=${(e) => openMenu(e.currentTarget, [
          ...serviceMenu(v.key),
          ...powerMenu(v.key),
          { label: "Rename…", icon: "edit", onClick: () => call("shellx.power_rename", v.key) },
          { sep: true },
          { label: "Remove from My machines", icon: "trash", onClick: () => call("shellx.power_forget", v.key) },
        ])} />
      </div>
    </div></div>`)}<//>
  </section>`;
}

// ------------------------------------------------------------------ the window
const KINDS = [{ value: "", label: "Pick your plug…" }, { value: "ha", label: "A switch in Home Assistant" },
  { value: "shelly", label: "Shelly plug" }, { value: "tasmota", label: "Tasmota plug" }];

const Row = ({ label, hint, children }) => html`<div class="cg-line"><span class="lbl">${label}</span>${children}
  ${hint ? html`<div class="small muted">${hint}</div>` : null}</div>`;

function Rule({ rule, set, remove }) {
  const day = (d) => set({ ...rule, days: rule.days.includes(d) ? rule.days.filter((x) => x !== d) : [...rule.days, d].sort() });
  const time = (k, label) => html`<label class="pw-time"><span>${label}</span>
    <input type="time" value=${rule[k]} onInput=${(e) => set({ ...rule, [k]: e.target.value })} /></label>`;
  return html`<div class="pw-rule">
    <div class="pw-days" role="group" aria-label="Days">${DAYS.map((d) => html`<button type="button" class=${cx("notr", rule.days.includes(d) && "on")}
      aria-pressed=${rule.days.includes(d) ? "true" : "false"} aria-label=${dayName(d, "long")} onClick=${() => day(d)}>${dayName(d, "short")}</button>`)}</div>
    ${time("on", "On at")}${time("off", "Off at")}
    <${Button} size="sm" kind="ghost" icon="trash" title="Remove this line" onClick=${remove} />
  </div>`;
}

function PowerDialog({ close, id }) {
  const [v, setV] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [tested, setTested] = useState(null);
  const [list, setList] = useState(null);
  useEffect(() => { call("shellx.power_form", id).then((r) => r && setV(r)); }, []);
  if (!v) return null;
  const put = (k) => (value) => { setTested(null); setErr(""); setV((o) => ({ ...o, [k]: value })); };
  const rules = v.rules;
  const setRules = (r) => { setErr(""); setV((o) => ({ ...o, rules: r })); };
  const ask = async (what, fn) => { setBusy(what); setErr(""); try { await fn(); } finally { setBusy(""); } };
  const find = () => ask("find", async () => {
    const r = await call("shellx.power_switches", v);
    if (!r) return;
    setList(r.switches);
    setErr(r.why || (r.switches.length ? "" : "Home Assistant has no switches yet."));
  });
  const test = () => ask("test", async () => setTested(await call("shellx.power_test", v)));
  const save = () => ask("save", async () => {
    const why = await call("shellx.power_save", v);
    if (why === "") close(); else if (why) setErr(why);
  });
  const unplug = async () => { if (await call("shellx.power_unplug", id)) close(); };
  const found = list || [];
  const entities = found.some((s) => s.entity === v.entity) || !v.entity ? found : [{ entity: v.entity, name: v.entity }, ...found];
  const ready = v.kind === "ha" ? v.entity && v.ha_address && (v.token || v.has_token) : v.kind && v.address;
  return html`<${Modal} title=${`Power: ${v.name}`} wide sticky cls="pw-dlg" onClose=${close}
    footer=${html`${v.set ? html`<${Button} kind="ghost" onClick=${unplug}>Forget the plug<//>` : null}<span class="grow"></span>
      <${Button} onClick=${close}>Cancel<//><${Button} kind="primary" disabled=${!ready || !!busy} onClick=${save}>Save<//>`}>
    <p class="sx-p">Put the machine on a smart plug, and PAD switches it on and off from here and from the phone page.</p>
    <div class="cg-lines">
      <${Row} label="Plug"><${Select} label="Plug" value=${v.kind} options=${KINDS} onChange=${put("kind")} /><//>
      ${v.kind === "ha" ? html`
        <${Row} label="Home Assistant's address" hint="All your machines use the same Home Assistant.">
          <${Field} value=${v.ha_address} onChange=${put("ha_address")} placeholder="192.168.1.10:8123" /><//>
        <${Row} label="Token" hint="In Home Assistant, open your profile, then Security, and create a long-lived access token.">
          <${Field} type="password" value=${v.token} onChange=${put("token")} placeholder=${v.has_token ? "Saved. Type a new one to change it." : ""} /><//>
        <${Row} label="Switch"><div class="row" style="gap:8px">
          <${Select} label="Switch" cls="grow" value=${v.entity} disabled=${!entities.length} onChange=${put("entity")}
            options=${[{ value: "", label: list ? "Pick the machine's switch…" : "Press Find switches first" }, ...entities.map((s) => ({ value: s.entity, label: s.name }))]} />
          <${Button} icon="search" busy=${busy === "find"} disabled=${!!busy || !v.ha_address || !(v.token || v.has_token)} onClick=${find}>Find switches<//></div><//>` : null}
      ${v.kind === "shelly" || v.kind === "tasmota" ? html`
        <div class="cg-two"><${Row} label="The plug's address"><${Field} value=${v.address} onChange=${put("address")} placeholder="192.168.1.50" /><//>
          <${Row} label="Outlet"><${Select} label="Outlet" title="Which outlet of a power strip the machine is in. A single plug is 1." value=${String(v.outlet)}
            options=${[1, 2, 3, 4, 5, 6, 7, 8].map(String)} onChange=${(n) => put("outlet")(parseInt(n, 10))} /><//></div>
        <${Row} label="Password" hint="Only if you set one on the plug.">
          <${Field} type="password" value=${v.password} onChange=${(p) => { put("password")(p); }} placeholder=${v.has_password ? "Saved. Type a new one to change it." : ""} /><//>
        ${v.has_password ? html`<div><${Button} size="sm" kind="ghost" onClick=${() => setV((o) => ({ ...o, password: "", has_password: false }))}>The plug has no password now<//></div>` : null}` : null}
      ${v.kind ? html`<div class="row" style="gap:10px"><${Button} icon="search" busy=${busy === "test"} disabled=${!ready || !!busy} onClick=${test}
          title="Asks the plug whether it is on. Nothing is switched.">Test<//>
        <span role="status" class=${cx("small", tested && (tested.ok ? "ok-ink" : "err-ink"))}>${tested ? tested.text : ""}</span></div>` : null}
    </div>
    <h3 class="h3 pw-h">Schedule</h3>
    ${rules.length ? null : html`<p class="muted small" style="margin:0">None yet. The machine goes on and off only when you press the button.</p>`}
    ${rules.map((r, i) => html`<${Rule} key=${i} rule=${r} set=${(n) => setRules(rules.map((o, j) => (j === i ? n : o)))} remove=${() => setRules(rules.filter((_o, j) => j !== i))} />`)}
    <div class="row wrap" style="gap:8px 14px">
      <${Button} size="sm" icon="plus" disabled=${rules.length >= 7} onClick=${() => setRules([...rules, { days: rules.length ? [] : [4], on: "18:00", off: "23:30" }])}>Add times<//>
      ${rules.length ? html`<${Check} checked=${v.awake} onChange=${put("awake")} label="Keep this computer awake for the schedule"
        title="Stops the computer going to sleep while PAD is open and a machine has a schedule. The screen can still turn off. On by default." />` : null}
    </div>
    ${rules.length ? html`<ul class="small muted pw-notes"><li>PAD has to be open for the schedule to work.</li>
      <li>Leave a time empty to use only the other one. An off time earlier than the on time is on the next day.</li>
      <li>If a game is being played when the machine should go off, PAD waits until it is over. Some machines can't tell PAD about a game. Those go off on time.</li></ul>` : null}
    ${err ? html`<p class="err-ink pw-err" role="alert">${err}</p>` : null}
  <//>`;
}
registerDialog("power", PowerDialog);
