// PAD-2465: the Network tab's Room lights page (webui/tabs/network_lights.py): the lights the machine tells what to do,
// and what each moment of a game does to them.
import { html, useState, useEffect, Card, Check, Note, Button, Field, Select, Seg, call, copyText } from "../core/ui.js";
import { Said } from "./home_page.js";
import { RoomScene } from "./room_scene.js";

const HA_STEPS = [
  "In Home Assistant, open Settings, then Automations & scenes, and create a new automation.",
  "Open the menu at the top right and pick Edit in YAML.",
  "Replace what is there with the copied text, and save.",
];

function Light({ l, i, busy }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => { copyText(await call("network.lights_automation", i)); setCopied(true); };
  return html`<div class="rl-light">
    <div class="net-oc-row">
      <span class="grow"><b>${l.title}</b> <span class="small muted">${l.kind === "ha" ? (l.title === "Home Assistant" ? "" : "Home Assistant") : "WLED"}
        <span class="mono"> ${l.address}</span></span></span>
      <${Button} size="sm" busy=${busy === `test:${i}`} disabled=${!!busy} title="Checks that it answers. The light does not change."
        onClick=${() => call("network.lights_test", i)}>Test<//>
      <${Button} size="sm" disabled=${!!busy} title="Takes it off this list" onClick=${() => call("network.lights_remove", i)}>Remove<//>
    </div>
    <${Said} text=${l.note} kind=${l.note_kind} />
    ${l.kind === "ha" ? html`<div class="rl-ha">
      <div class="net-field"><span class="lbl">Lights that follow the game</span>
        <${Field} value=${l.entities} mono placeholder="light.living_room" title="Their ids in Home Assistant, with commas between them"
          onChange=${() => {}} onCommit=${(v) => v !== l.entities && call("network.lights_entities", i, v)} /></div>
      <div class="net-oc-row"><${Button} size="sm" icon="copy" onClick=${copy}>Copy the automation<//>
        ${copied ? html`<${Said} text="Copied." kind="ok" />` : null}</div>
      <ol class="net-uses small">${HA_STEPS.map((t) => html`<li key=${t}>${t}</li>`)}</ol>
      <span class="small muted">Do this once. You can change the looks later without copying it again.</span>
    </div>` : null}
  </div>`;
}

function AddLight({ r, busy }) {
  const [kind, setKind] = useState("wled");
  const [address, setAddress] = useState("");
  const [ids, setIds] = useState("");
  const [waiting, setWaiting] = useState(false);
  const ha = kind === "ha";
  useEffect(() => {                       // it landed on the list: the boxes are ready for the next one
    if (waiting && busy !== "add") { setWaiting(false); if (r.note_kind !== "err") { setAddress(""); setIds(""); } }
  }, [busy, r.lights.length]);
  if (r.lights.length >= r.max) return html`<span class="small muted">${`The machine can drive ${r.max} lights, and they are all here.`}</span>`;
  const add = async () => { if (await call("network.lights_add", kind, address, "", ids)) setWaiting(true); };
  return html`<div class="rl-add">
    <div class="net-oc-row"><span class="lbl">Add</span>
      <${Seg} value=${kind} onChange=${setKind} options=${[
        { value: "wled", label: "A WLED light", title: "A light strip or lamp that runs WLED. The machine talks to it directly." },
        { value: "ha", label: "Home Assistant", title: "Any light Home Assistant can switch, like Hue. The machine tells Home Assistant." }]} /></div>
    <div class="net-oc-row">
      <div class="net-field grow"><span class="lbl">${ha ? "Home Assistant's address" : "The light's address"}</span>
        <${Field} value=${address} mono placeholder=${ha ? "192.168.1.10:8123" : "192.168.1.50"} onChange=${setAddress} delay=${0} /></div>
      ${ha ? html`<div class="net-field grow"><span class="lbl">Lights that follow the game</span>
        <${Field} value=${ids} mono placeholder="light.living_room" onChange=${setIds} delay=${0}
          title="Their ids in Home Assistant, with commas between them" /></div>` : null}
      <${Button} kind="primary" cls="rl-go" busy=${busy === "add"} disabled=${!!busy || !address.trim()} onClick=${add}>Add<//>
    </div>
    <span class="small muted">${ha
      ? "In your router, give Home Assistant an address that stays the same. The machine finds it by this number."
      : "In your router, give the light an address that stays the same. The machine finds it by this number."}</span>
  </div>`;
}

// a moment this game's program does not let the machine see
const UNSEEN = {
  multiball: "This game does not tell when multiball starts.",
  jackpot: "This game does not tell when one is scored.",
  tilt: "This game does not tell when it is tilted.",
};

// PAD-2616: a moment's name shows it in the drawn room; the real lights stay as they are
function Name({ text, off, onClick }) {
  return off ? html`<b class="rl-name">${text}</b>`
    : html`<button type="button" class="rl-name rl-see" title="Shows it in the room above. Your lights do not change." onClick=${onClick}>${text}</button>`;
}

function Look({ m, busy, any, see }) {
  const [level, setLevel] = useState(m.level);
  useEffect(() => setLevel(m.level), [m.level]);
  const set = (fields) => call("network.lights_look", m.key, fields);
  const lit = m.look !== "nothing" && m.known;
  const live = (fields) => see(m.key, fields);              // PAD-2616: the drawn room goes with the slider and the color box
  return html`<div class="rl-look" role="group" aria-label=${m.name}>
    <${Name} text=${m.name} off=${!lit} onClick=${() => see(m.key)} />
    ${m.known ? html`<${Select} sm value=${m.look} label=${m.name} options=${m.looks.map(([value, label]) => ({ value, label }))}
        onChange=${(v) => { set({ look: v }); if (v !== "nothing") see(m.key); }} />`
      : html`<span class="small muted rl-none">${UNSEEN[m.key]}</span>`}
    ${lit ? html`<label class="rl-level"><input type="range" min="1" max="100" value=${level} aria-label=${`Brightness: ${m.name}`}
        onInput=${(e) => { setLevel(Number(e.target.value)); live({ level: Number(e.target.value) }); }} onChange=${(e) => set({ level: Number(e.target.value) })} />
      <span class="mono small">${level}%</span></label>` : html`<span></span>`}
    ${lit && m.look !== "dim" ? html`<input type="color" class="net-oc-colour" value=${m.color} aria-label=${`Color: ${m.name}`}
        onInput=${(e) => live({ color: e.target.value })}
        onChange=${(e) => set({ color: e.target.value })} />` : html`<span></span>`}
    ${lit ? html`<${Button} size="sm" busy=${busy === `try:${m.key}`} disabled=${!!busy || !any}
        title=${any ? "Shows it on your lights for a few seconds, then puts them back" : "Add a light first"}
        onClick=${() => { see(m.key); call("network.lights_try", m.key); }}>Try<//>` : html`<span></span>`}
  </div>`;
}

export function RoomLights({ n, ways }) {
  const r = n.lights;
  const [picked, setPicked] = useState(null);               // {key, at, hold}: the moment the drawn room shows
  const [drag, setDrag] = useState(null);                   // {key, level?, color?}: not kept by the app yet
  const looks = JSON.stringify(r && r.moments);
  useEffect(() => setDrag(null), [looks]);
  if (!r) return null;
  const see = (key, fields) => {
    setPicked({ key, at: performance.now(), hold: !!fields });
    if (fields) setDrag((d) => ({ ...(d && d.key === key ? d : {}), key, ...fields }));
  };
  if (r.missing) return html`<${Card} cls="net-opt goto-room-lights" title="Room lights"><${Note}>${r.missing}<//><//>`;
  const busy = n.lights_busy || "";
  const any = r.lights.length > 0;
  return html`<${Card} cls="net-opt goto-room-lights" title="Your lights">
      <p class="net-does">The machine tells the lights itself, so no computer has to be on. It needs to be on the same home network
        as the lights.${r.goes ? ` ${r.goes}` : ""}</p>
      <${Check} checked=${r.on} disabled=${!any} wrap label="The lights follow the game" title=${any ? "" : "Add a light first"}
        onChange=${(v) => call("network.lights_on", v)} />
      ${r.lights.map((l, i) => html`<${Light} key=${l.address} l=${l} i=${i} busy=${busy} />`)}
      <${AddLight} r=${r} busy=${busy} />
      <${Said} text=${r.note} kind=${r.note_kind} />
      ${ways}
    <//>
    <${Card} cls="net-opt" title="What they do">
      <${RoomScene} moments=${r.moments.map((m) => (drag && drag.key === m.key ? { ...m, ...drag } : m))} room=${n.room} picked=${picked} busy=${busy} />
      <p class="small muted">Click a moment's name to see it in the room. Your real lights do not change.</p>
      <div class="rl-looks">${r.moments.map((m) => html`<${Look} key=${m.key} m=${m} busy=${busy} any=${any} see=${see} />`)}
        <div class="rl-look"><${Name} text="After the game" onClick=${() => see("over")} /><span class="muted rl-back">Back to how they were before it</span></div>
      </div>
      <p class="small muted">A light that is off when the game starts goes off again after it. If the machine is switched off during a
        game, the lights stay as they are.</p>
    <//>`;
}
