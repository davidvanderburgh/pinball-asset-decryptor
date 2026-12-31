// Key Server (PAD-1936): the JJP security keys stay in this PC and machines
// borrow theirs over the network, or a key stays in its machine and PAD borrows
// it (PAD-2787).  Python half: webui/tabs/key_server.py.
// The rows are the running key server's own (pinball_decryptor/keyserver).

import { html, PageHead, Card, Button, Field, Select, Seg, Check, Note, call, tip, useEffect } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { MoveList } from "../core/movelist.js";

export const css = true;

function KeyRow({ k, games, tips }) {
  const options = [{ value: "", label: "Which game is this key for?" }]
    .concat(games.map((g) => ({ value: g[0], label: g[1] })));
  return html`<div class=${"ks-key " + (k.used ? "used" : k.free ? "free" : "")}>
    <img src="/static/img/security_key.png" alt="" />
    <div class="grow">
      <div class="row" style="gap:10px">
        <${Select} value=${k.game || ""} options=${options} width=${260} title=${tips.game}
          onChange=${(v) => call("key_server.name_key", k.id, v)} />
        <span class="small muted">${k.port}</span>
      </div>
      <div class="ks-status"><span class="ks-dot"></span>${k.status}</div>
    </div>
    <${Button} kind="ghost" disabled=${!k.used} title=${tips.back}
      onClick=${() => call("key_server.take_back", k.busid)}>Take back<//>
  </div>`;
}

function OtherPc({ o, tips }) {
  return html`<div class="stack" style="gap:6px">
    <div class="row" style="gap:10px">
      <b class="grow">${o.title}</b>
      ${o.saved ? html`<${Button} kind="ghost" title=${tips.forget}
        onClick=${() => call("key_server.forget_other", o.host)}>Forget<//>` : null}
    </div>
    ${o.note ? html`<span class="small muted">${o.note}</span>` : null}
    ${o.keys.map((k) => html`<div class=${"ks-key " + (k.used ? "used" : k.free ? "free" : "")}>
      <img src="/static/img/security_key.png" alt="" style="width:36px;height:36px" />
      <div class="grow">
        <div class="row" style="gap:10px"><span class=${k.named ? "" : "muted"}>${k.game}</span>
          <span class="small muted">${k.port}</span></div>
        <div class="ks-status"><span class="ks-dot"></span>${k.status}</div>
      </div>
    </div>`)}
  </div>`;
}

export default function KeyServer() {
  const s = useNs("key_server");
  const tips = Object.assign({}, s.tips, s.role_tips);
  const lends = s.keeps === "machine";
  const v = s.view;
  useEffect(() => {
    call("key_server.refresh");
    const t = setInterval(() => call("key_server.refresh"), 2000);
    return () => clearInterval(t);
  }, []);
  const vt = Object.assign({}, v ? v.tips : {});
  const sticks = s.sticks || [];
  const picked = sticks.find((d) => d.path === s.stick);
  return html`<div class="page">
    <${PageHead} title="Key Server" sub=${s.intro} />
    <div class="stack" style="gap:14px">
      <${Card} title="Security keys in this PC" extra=${s.ok ? html`<div class="row" style="gap:8px">
          ${s.running
            ? html`<${Button} kind="ghost" title=${tips.window} onClick=${() => call("key_server.open_window")}>Open its window<//>
                   <${Button} kind="ghost" title=${tips.stop} onClick=${() => call("key_server.stop")}>Stop<//>`
            : html`<${Button} kind="primary" title=${tips.start} onClick=${() => call("key_server.start")}>Start the key server<//>`}
        </div>` : null}>
        ${!s.ok ? html`<${Note}>${s.not_windows}<//>` : html`<div class="stack" style="gap:8px">
          ${!s.running ? html`<span class="muted">${s.stopped}</span>` : null}
          ${s.running && v ? (v.keys.length
            ? html`<${MoveList} class="stack" style="gap:8px">${v.keys.map((k) => html`<${KeyRow} key=${k.id} k=${k} games=${v.games} tips=${vt} />`)}<//>`
            : html`<span class="muted">${v.empty}</span>`) : null}
          ${s.running && v ? v.waiting.map((w) => html`<span class="small warn-ink">${w}</span>`) : null}
          <div class="row" style="gap:14px">
            ${s.running && v && v.share ? html`<${Button} title=${vt.share} disabled=${s.working}
              onClick=${() => call("key_server.share")}>Share keys with the network<//>` : null}
            <${Check} checked=${!!s.startup} label="Start with Windows" title=${tips.startup}
              onChange=${(on) => call("key_server.start_with_windows", on)} />
          </div>
          ${s.running && v && v.machines.length ? html`<div class="stack" style="gap:2px">
            <span class="small muted">Asked for a key in the last day:</span>
            ${v.machines.map((m) => html`<span class="small">${m}</span>`)}
          </div>` : null}
        </div>`}
      <//>
      <${Card} title="Keys on other PCs">
        <div class="stack" style="gap:10px">
          <span class="small muted">${s.others_intro}</span>
          ${(s.others || []).length
            ? s.others.map((o) => html`<${OtherPc} key=${o.host} o=${o} tips=${tips} />`)
            : html`<span class="muted">${s.no_others}</span>`}
          <div class="row" style="gap:8px">
            <${Field} ns="key_server" k="other" value=${s.other} mono width=${220}
              title=${tips.add} placeholder="PC name or address" />
            <${Button} title=${tips.add} onClick=${() => call("key_server.add_other")}>Add<//>
          </div>
        </div>
      <//>
      <${Card} title="Set up a JJP machine">
        <div class="stack" style="gap:12px">
          <div class="row" style="gap:10px" ...${tip(tips.keeps)}>
            <b>Where does the key stay?</b>
            <${Seg} ns="key_server" k="keeps" value=${s.keeps || "pc"}
              options=${[{ value: "pc", label: "In this PC" },
                         { value: "machine", label: "In the machine" }]} />
          </div>
          <div class="stack" style="gap:6px">
            <b>With a USB stick</b>
            <span class="small muted">${tips.stick}</span>
            ${sticks.length ? html`<div class="row" style="gap:8px">
              <${Select} ns="key_server" k="stick" value=${s.stick || ""} width=${300} title=${tips.pick}
                options=${(sticks.length > 1 ? [{ value: "", label: "Pick the USB stick" }] : [])
                  .concat(sticks.map((d) => ({ value: d.path, label: d.label })))} />
              <${Button} kind="primary" disabled=${!picked} title=${tips.stick}
                onClick=${() => call("key_server.setup_stick", "install")}>Write the setup stick<//>
              <${Button} kind="ghost" disabled=${!picked} title=${tips.undo}
                onClick=${() => call("key_server.setup_stick", "remove")}>Write a take-off stick<//>
            </div>` : html`<span class="warn-ink">${s.no_stick}</span>`}
            ${picked && picked.fs && !picked.fat ? html`<${Note} kind="warn">This stick is ${picked.fs}. The machine
              reads FAT32 sticks: format it FAT32 first.<//>` : null}
            <span class="small"><b>On the machine</b></span>
            <ol class="ks-steps small">${(s.steps || []).map((t) => html`<li>${t}</li>`)}</ol>
            ${s.after ? html`<span class="small"><b>Afterwards</b></span>
              <span class="small">${s.after}</span>` : null}
            <span class="small muted">${s.undo_after}</span>
          </div>
          <div class="stack" style="gap:6px">
            <b>Over the network</b>
            <span class="small muted">${tips.net}</span>
            <div class="row" style="gap:8px">
              <${Field} ns="key_server" k="machine" value=${s.machine} mono width=${220}
                title=${tips.address} placeholder="Machine address" />
              <${Button} disabled=${s.working} title=${tips.net}
                onClick=${() => call("key_server.setup_network", "install")}>Set up over the network<//>
              <${Button} kind="ghost" disabled=${s.working} title=${tips.net_undo}
                onClick=${() => call("key_server.setup_network", "remove")}>Take it off<//>
            </div>
          </div>
          ${lends ? html`<div class="stack" style="gap:6px">
            <b>Use the machine's key in PAD</b>
            <span class="small muted">${s.use_text}</span>
            <div class="row" style="gap:8px">
              <${Button} kind="primary" disabled=${!(s.machine || "").trim()} title=${tips.use}
                onClick=${() => call("key_server.use_in_emulate")}>Use this machine's key in Emulate<//>
            </div>
          </div>` : null}
        </div>
      <//>
      ${s.msg ? html`<span class=${"small " + (s.bad ? "warn-ink" : "muted")}>${s.msg}</span>` : null}
    </div>
  </div>`;
}
