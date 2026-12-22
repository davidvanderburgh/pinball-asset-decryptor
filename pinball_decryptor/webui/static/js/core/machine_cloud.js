// PAD-1794: the crash reports a machine sends PAD's server by itself, for when this app is closed. Shown under
// Game history in My machines' panel (shell.js) and the Network tab's Machine care (tabs/network.js). State is the
// `network` namespace's `hist.cloud` (webui/tabs/network.py: _cloud_view) and `cloud_busy`.
import { html, useState, Button, Check, cx } from "./ui.js";
import { call } from "./rpc.js";

export const CLOUD_TIP = {
  on: "Lets the machine send a report to PAD's server when the game crashes or stops responding, and one health line "
    + "a day. Only this computer can read them. Off by default.",
  share: "Also sends a crash in a mode you loaded from someone to that mode's maker, so they can fix it. They don't "
    + "see which machine it came from.",
  send: "The machine sends what is new straight away, instead of within the next few minutes.",
  check: "Reads what the machine has sent from PAD's server. The app also does this when it starts.",
  off: "The machine stops sending reports. The ones it sent are deleted from the server and this computer.",
};

export function MachCloud({ n, careOff, small }) {
  const c = (n.hist || {}).cloud || {};
  const [open, setOpen] = useState(-1);
  const sz = small ? "sm" : undefined;
  if (c.available === false) return null;
  const rows = c.rows || [];
  return html`<div class="mach-cloud">
    <span class=${small ? "mach-h" : "lbl"}>Sent by the machine</span>
    <span class="muted small">${c.on
      ? "The machine sends its crash reports to PAD's server by itself, so they reach this computer even when the "
        + "app was closed. The server keeps them for 30 days."
      : "When this app is closed, a crash stays on the machine until the app finds it. The machine can send its "
        + "crash reports to PAD's server instead, so they show here when the app opens. Off by default."}</span>
    ${c.summary ? html`<span class="small">${c.summary}</span>` : null}
    ${c.last ? html`<span class="small muted">${c.last}</span>` : null}
    ${rows.length ? html`<div class="care-hist"><table class=${small ? "mach-hist-t" : "net-fields"}>
      <thead><tr><th>When</th><th>What</th><th>Game</th><th>Mode</th><th></th></tr></thead>
      <tbody>${rows.map((r, i) => html`<tr key=${i} class=${cx(r[5] && "care-crash", "cloud-row")}
          onClick=${() => setOpen(open === i ? -1 : i)} title="Click to show or hide the report">
        <td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td><td>${r[3]}</td>
        <td>${r[6] ? "shared with the maker" : ""}</td></tr>
        ${open === i ? html`<tr key=${"b" + i}><td colspan="5"><pre class="cloud-body">${r[4]}</pre></td></tr>` : null}`)}
      </tbody></table></div>` : null}
    <div class="row wrap">
      ${c.on ? html`
        <${Button} size=${sz} disabled=${!n.address || n.cloud_busy} busy=${n.cloud_busy} done=${n.care_kind === "ok"} title=${CLOUD_TIP.check}
          onClick=${() => call("network.cloud_fetch")}>${n.cloud_busy ? "Checking…" : "Check for reports"}<//>
        <${Button} size=${sz} disabled=${careOff} busy=${n.care_busy === "Sending the reports now"} done=${n.care_kind === "ok"} title=${CLOUD_TIP.send} onClick=${() => call("network.cloud_send")}>Send now<//>
        <${Button} size=${sz} disabled=${careOff} title=${CLOUD_TIP.off} onClick=${() => call("network.cloud_set", false)}>Stop sending…<//>`
      : html`<${Button} size=${sz} disabled=${careOff} title=${CLOUD_TIP.on}
          onClick=${() => call("network.cloud_set", true, false)}>Let the machine send its crash reports…<//>`}
    </div>
    ${c.on ? html`<${Check} checked=${!!c.share} disabled=${careOff} title=${CLOUD_TIP.share}
        label="Share crashes with the mode's maker" onChange=${(v) => call("network.cloud_share", v)} />` : null}
  </div>`;
}
