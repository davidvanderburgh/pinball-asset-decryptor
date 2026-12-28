// Connect an AI agent (PAD-2625): switches agent access on, adds PAD to the agent's MCP servers and waits until the
// agent has really connected. Python: webui/shellx_agent.py.
import { html, useEffect, useState, Modal, Button, Select, Icon, Note, Spinner, Check, copyText, cx } from "./core/ui.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { useWin } from "./shellx_win.js";

const TRY = "What is open in PAD right now, and what can you do for me there?";

function Step({ n, title, done, off, children }) {
  return html`<section class=${cx("sx-ag-step", off && "off")} inert=${off || undefined}>
    <span class=${cx("sx-ag-n", done && "done")} aria-hidden="true">${done ? html`<${Icon} name="check" />` : n}</span>
    <div class="sx-ag-b"><h3 class="h3">${title}</h3>${children}</div>
  </section>`;
}

function AgentSetupDialog({ close }) {
  const [uid, onClose] = useWin(close);
  const [st, setSt] = useState({ on: false, connected: [] });
  const [list, setList] = useState(null);
  const [key, setKey] = useState("");
  const [inList, setInList] = useState(null);          // null: still looking
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState("");
  const [hand, setHand] = useState(false);
  const look = () => call("shellx.agent_status").then((r) => r && setSt(r), () => {});
  useEffect(() => {
    look();
    call("shellx.agent_list").then((l) => { setList(l); setKey((k) => k || l[0].key); });
    const t = setInterval(look, 2000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!key) return undefined;
    let live = true;
    setInList(null); setErr(""); setCopied(""); setHand(key === "other");
    call("shellx.agent_added", key).then((r) => live && setInList(r), () => live && setInList(""));
    return () => { live = false; };
  }, [key]);
  const a = (list || []).find((x) => x.key === key);
  const run = async (what) => {
    setBusy(true); setErr("");
    try {
      await call(what, key);
      setInList(await call("shellx.agent_added", key));
    } catch (e) { setErr(e.message || String(e)); }
    setBusy(false);
  };
  const copy = (what, text) => { copyText(text); setCopied(what); };
  const who = st.connected;
  return html`<${Modal} title="Connect an AI agent" icon="robot" wide onClose=${onClose} cls=${cx(uid, "sx-ag")}
      footer=${html`<${Button} kind=${who.length ? "primary" : ""} onClick=${close}>${who.length ? "Done" : "Close"}<//>`}>
    <p>An AI agent is an AI app that can do things on this PC as well as chat. Connected to PAD, it works PAD for you: ask it for a light show, new sounds or a finished card, and watch it happen here.</p>
    <${Step} n="1" title="Let agents in" done=${st.on}>
      <${Check} label="Let AI agents control PAD" checked=${st.on}
        onChange=${(v) => call("shellx.agent_access", v).then(look)} />
      <div class="small muted">Only agents on this PC can connect, and only while PAD is open. You can switch it off at any time.</div>
    <//>
    <${Step} n="2" title="Add PAD to your agent" done=${inList === "yes"} off=${!st.on}>
      <div class="row">
        <${Select} label="Your agent" value=${key} onChange=${setKey} width=${240}
          options=${(list || []).map((x) => ({ value: x.key, label: x.found ? x.label : `${x.label} (not found on this PC)` }))} />
        ${a && a.auto ? html`<${Button} kind=${inList === "yes" ? "" : "primary"} disabled=${busy || inList === null || !a.found}
          onClick=${() => run("shellx.agent_add")}>${inList === "yes" ? "Add it again" : `Add PAD to ${a.label}`}<//>` : null}
        ${busy || (key && inList === null) ? html`<${Spinner} />` : null}
        ${inList && !busy ? html`<${Button} kind="ghost" onClick=${() => run("shellx.agent_remove")}>Remove<//>` : null}
      </div>
      ${a && !a.found ? html`<div class="small muted">Get it from <a role="link" tabindex="0" onClick=${() => call("shellx.open_link", a.url)}
          onKeyDown=${(e) => { if (e.key === "Enter") call("shellx.open_link", a.url); }}>${a.url}</a>, start it once, then open this window again.</div>` : null}
      ${inList === "old" ? html`<${Note} kind="warn">${a.label} starts PAD from another folder. Add PAD again to correct it.<//>` : null}
      ${err ? html`<${Note} kind="error">${err}<//>` : null}
      <div class="small muted">An AI chat in a web browser can't connect to PAD. It has to be an app on this PC.</div>
      ${a && a.auto ? html`<${Button} size="sm" kind="ghost" onClick=${() => setHand(!hand)}>${hand ? "Hide the manual way" : "Do it by hand instead"}<//>` : null}
      ${a && hand ? html`<div class="sx-ag-hand">
        <div class="small">${a.hand.where}</div>
        <pre class="mono">${a.hand.text}</pre>
        <${Button} size="sm" onClick=${() => copy("hand", a.hand.text)}>${copied === "hand" ? "Copied" : "Copy"}<//>
      </div>` : null}
    <//>
    <${Step} n="3" title="Restart the agent" done=${who.length > 0} off=${!st.on}>
      <div>${a ? a.after : ""}</div>
      <div class=${cx("sx-ag-wait", who.length && "ok")} role="status">
        ${who.length ? html`<${Icon} name="check" /> <b>Connected: ${who.join(", ")}</b>`
          : html`<${Spinner} /> <span>Waiting for the agent to connect…</span>`}
      </div>
    <//>
    <${Step} n="4" title="Ask it something" off=${!who.length}>
      <div class="sx-ag-try">${TRY}</div>
      <${Button} size="sm" onClick=${() => copy("try", TRY)}>${copied === "try" ? "Copied" : "Copy"}<//>
    <//>
  <//>`;
}
registerDialog("agent_setup", AgentSetupDialog);
