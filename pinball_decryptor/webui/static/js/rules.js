// PAD-2777: house rules on My machines - which set a machine plays by, the switch, and the window the sets are made in.
// The Python half is webui/rules_host.py.
import { html, useEffect, useState, Button, Check, Field, Icon, Modal, Select, cx, openMenu, tip } from "./core/ui.js";
import { call } from "./core/rpc.js";
import { openDialog, registerDialog } from "./core/dialogs.js";

const LEAVE = "";                     // a set that does not touch a setting
const edit = (key) => openDialog("rules", { id: key });
const TIP = { head: "House rules", lines: ["The set of rules this machine plays by now. Press to switch.", "Switching starts the machine's game again. High scores and audits stay."] };
const TIP_LIVE = { head: "House rules", lines: ["The set of rules this machine plays by now. Press to switch.", "The game keeps running and plays by the new rules at once."] };
const PIN_TIP = "The phone page asks for a PIN before it switches a machine's rules. Off by default. A Stern machine uses the PIN you gave Play times. All other machines use the PIN you type here.";
const GO_TIP = "Saves the sets and puts this one on the machine. Its game starts again, which takes about a minute. High scores and audits stay.";
const GO_TIP_LIVE = "Saves the sets and puts this one on the machine. The game keeps running. High scores and audits stay.";

const setItems = (key, rules, v) => rules.sets.map((s) => ({ label: s.name, icon: s.id === v.on ? "check" : "play", disabled: !!v.going || v.asking || s.id === v.on,
  onClick: () => call("shellx.rules_switch", key, s.id) }));

// the machine's part of its More menu; nothing for a machine that can't have rules
export function rulesMenu(key, rules) {
  const v = rules && rules.machines && rules.machines[key];
  if (!v) return [];
  const sets = setItems(key, rules, v);
  return [{ sep: true },
    ...(sets.length ? [{ label: "Switch house rules to", icon: "play", submenu: sets }] : []),
    { label: "House rules…", icon: "edit", onClick: () => edit(key) }];
}

export function RulesChip({ id, rules }) {
  const v = rules && rules.machines && rules.machines[id];
  if (!v || !rules.sets.length || !(v.known || v.going || v.asking)) return null;
  const name = (ident) => (rules.sets.find((s) => s.id === ident) || {}).name;
  if (v.going) return html`<span class="muted small mach-rules-going">Switching to ${name(v.going)}…</span>`;
  return html`<button type="button" class="mach-rules" disabled=${v.asking} ...${tip(v.live ? TIP_LIVE : TIP)}
    onClick=${(e) => openMenu(e.currentTarget, [...setItems(id, rules, v), { sep: true }, { label: "Change the sets…", icon: "edit", onClick: () => edit(id) }])}>
    Rules: <b class="notr">${name(v.on) || html`<span>its own</span>`}</b><${Icon} name="down" /></button>`;
}

const word = (s, n) => s.words[String(n)] || String(n);
// what this machine makes of a value, where its menu counts another way: a volume up to 20, extra balls only on or off
const own = (now, s, n) => (now && now.own && now.own[s.id] ? now.own[s.id][n - s.low] : "");

function Rules({ id, close }) {
  const [v, setV] = useState(null);
  const [at, setAt] = useState(0);
  const [pin, setPin] = useState(false);
  const [code, setCode] = useState("");
  const [sets, setSets] = useState([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let gone = false;
    call("shellx.rules_form", id).then((f) => {
      if (gone) return;
      if (!f) { close(); return; }
      setV(f); setSets(f.sets); setPin(f.pin);
    });
    return () => { gone = true; };
  }, []);
  const title = v ? "House rules for " + v.name : "House rules";
  if (!v) return html`<${Modal} title="House rules" onClose=${close}><p class="muted">Reading the machine's settings…</p><//>`;
  const one = sets[at] || sets[0];
  const change = (to) => { setErr(""); setSets((all) => all.map((s, i) => (i === sets.indexOf(one) ? { ...s, ...to } : s))); };
  const put = (key) => (text) => {
    const values = { ...one.values };
    if (text === LEAVE) delete values[key]; else values[key] = parseInt(text, 10);
    change({ values });
  };
  const add = () => { setSets([...sets, { id: "", name: "", values: v.now ? { ...v.now.values } : { balls: 3 } }]); setAt(sets.length); };
  const remove = () => { setErr(""); setSets(sets.filter((s) => s !== one)); setAt(0); };
  const save = async () => {
    setBusy(true);
    const why = await call("shellx.rules_save", sets, pin, code, id);
    setBusy(false);
    setErr(why || "");
    return !why;
  };
  const done = async () => { if (await save()) close(); };
  // a set just made has no id until it is saved, so it is switched to from the machine's menu afterwards
  const go = async () => { if (await save()) { close(); call("shellx.rules_switch", id, one.id); } };
  const options = (s) => {
    const lim = v.now && v.now.limits[s.id], low = lim ? Math.max(s.low, lim[0]) : s.low, high = lim ? Math.min(s.high, lim[1]) : s.high;
    const set = one.values[s.id], all = [];
    for (let n = low; n <= high; n++) all.push(n);
    if (set !== undefined && !all.includes(set)) all.push(set);
    return [{ value: LEAVE, label: "Leave as it is" }, ...all.map((n) => ({ value: String(n), label: own(v.now, s, n) ? `${word(s, n)} (this machine: ${own(v.now, s, n)})` : word(s, n) }))];
  };
  return html`<${Modal} title=${title} onClose=${close} cls="hr-dlg" footer=${html`
      <${Button} onClick=${close}>Cancel<//><${Button} disabled=${busy} onClick=${done}>Save<//>
      <${Button} kind="primary" icon="play" disabled=${busy || !one || !one.id || !v.now} title=${v.live ? GO_TIP_LIVE : GO_TIP}
        onClick=${go}>Save and switch to ${one && one.name ? html`<span class="notr">${one.name}</span>` : "it"}<//>`}>
    <p class="sx-p">Make sets of rules, and switch the machine from one to another between games, here or on the phone page. All your machines share the sets.</p>
    ${v.why ? html`<p class="err-ink" role="alert" style="margin:0">${v.why}</p>` : null}
    <div class="hr-tabs" role="tablist" aria-label="Sets">
      ${sets.map((s, i) => html`<button type="button" role="tab" key=${i} aria-selected=${s === one} class=${cx("hr-tab", s === one && "on")} onClick=${() => setAt(i)}>${s.name ? html`<span class="notr">${s.name}</span>` : "New set"}</button>`)}
      <${Button} size="sm" icon="plus" disabled=${sets.length >= v.most} onClick=${add}>Add a set<//>
    </div>
    ${one ? html`<div class="hr-set">
      <div class="row wrap" style="gap:8px"><label class="row grow" style="gap:10px"><span>Name</span><${Field} cls="grow" value=${one.name} maxLength=${v.longest} placeholder="Name of this set" onChange=${(name) => change({ name })} /></label>
        <${Button} size="sm" icon="undo" disabled=${!v.now} title="Fills this set with the settings the machine has now." onClick=${() => change({ values: { ...v.now.values } })}>Copy from the machine<//>
        <${Button} size="sm" icon="trash" disabled=${sets.length < 2} onClick=${remove}>Delete<//></div>
      <div class="hr-grid">
        <b class="muted small">Setting</b><b class="muted small">In this set</b><b class="muted small">On the machine now</b>
        ${v.settings.map((s) => html`<span key=${s.id + "l"}>${s.label}</span>
          <${Select} key=${s.id + "s"} label=${s.label} value=${one.values[s.id] === undefined ? LEAVE : String(one.values[s.id])} options=${options(s)} onChange=${put(s.id)} />
          <span class="muted" key=${s.id + "n"}>${!v.now ? "" : v.now.values[s.id] === undefined ? "Not on this game" : own(v.now, s, v.now.values[s.id]) || word(s, v.now.values[s.id])}</span>`)}
      </div></div>` : null}
    <${Check} checked=${pin} onChange=${setPin} label="Ask for a PIN on the phone page" title=${PIN_TIP} />
    ${pin ? html`<label class="row hr-code" style="gap:10px"><span>PIN for machines without Play times</span><${Field} value=${code} maxLength=${4} placeholder=${v.code ? "Set. Type to change" : "4 digits"} onChange=${setCode} /></label>` : null}
    ${err ? html`<p class="err-ink" role="alert" style="margin:0">${err}</p>` : null}
  <//>`;
}
registerDialog("rules", Rules);
