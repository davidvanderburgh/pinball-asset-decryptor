// The agent panel (PAD-2632): a chat with the user's own AI agent, to the right of the tabs on every screen.
// The Python half is webui/tabs/agent_panel.py.  Everything an agent or a person wrote is drawn as text (never as
// HTML) and marked notr, so that the page's translation leaves it alone.

import { html, Modal, cx, tip, copyText, pageZoom, useEffect, useLayoutEffect, useRef, useState, Icon, Button, Note, Spinner } from "./core/ui.js";
import { useNs, state } from "./core/store.js";
import { call } from "./core/rpc.js";
import { loadCss } from "./core/loadcss.js";
import { openDialog, registerDialog } from "./core/dialogs.js";

loadCss("/static/css/tabs/agentpanel.css");

function IconBtn({ icon, label, title, cls, disabled, onClick }) {
  return html`<button type="button" class=${cx("btn ghost sm icon", cls)} disabled=${!!disabled} onClick=${onClick} ...${tip(title || label)} aria-label=${label}><${Icon} name=${icon} /></button>`;
}

// ------------------------------------------------------------------ its width
const KEY = "pad.agent.w", W = 380, W_MIN = 300, W_MAX = 720;
const REST_MIN = 700;                   // with less than this left for the tabs, the panel lies over them instead
let width = (() => { try { return Number(localStorage.getItem(KEY)) || W; } catch (e) { return W; } })();
let resized = () => {};
const clamp = (w) => Math.round(Math.max(W_MIN, Math.min(W_MAX, w)));
function setWidth(w) {
  width = clamp(w);
  try { localStorage.setItem(KEY, String(width)); } catch (e) { /* private mode */ }
  resized();
}

// What the panel takes from a window *win* wide (applyBreakpoints in shell.js lays the tabs out in the rest).
export function agentSpace(win) {
  const a = state.agentpanel || {}, cl = document.documentElement.classList;
  const on = !!(a.enabled && a.open), w = Math.min(width, Math.max(W_MIN, win - 60)), over = on && win - w < REST_MIN;
  cl.toggle("ap-open", on);
  cl.toggle("ap-over", over);
  document.documentElement.style.setProperty("--agent-w", w + "px");
  return on && !over ? w : 0;
}

function Split() {
  const drag = (e) => {
    if (e.button) return;
    e.preventDefault();
    const x0 = e.clientX, w0 = width, cl = document.documentElement.classList;
    const move = (ev) => setWidth(w0 - (ev.clientX - x0) / pageZoom());
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); cl.remove("dragging-rail"); };
    cl.add("dragging-rail");
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };
  const key = (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    setWidth(width + (e.key === "ArrowLeft" ? 24 : -24));
  };
  return html`<div class="railsplit ap-split" role="separator" aria-orientation="vertical" aria-label="Agent panel size" tabindex="0"
    ...${tip("Drag to make the agent panel wider or narrower. Double-click for its usual width.")}
    onPointerDown=${drag} onDblClick=${() => setWidth(W)} onKeyDown=${key}><span class="knob"></span></div>`;
}

// ------------------------------------------------------------------ an agent's text: a little Markdown
const INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>)\]]+[^\s<>)\].,;:!?'"])/g;
function inline(s) {
  const out = [];
  let at = 0;
  for (const m of s.matchAll(INLINE)) {
    if (m.index > at) out.push(s.slice(at, m.index));
    if (m[1]) out.push(html`<code>${m[1].slice(1, -1)}</code>`);
    else if (m[2]) out.push(html`<b>${m[2].slice(2, -2)}</b>`);
    else { const u = m[4] || m[5]; out.push(html`<a href=${u} target="_blank" rel="noopener noreferrer" ...${tip(u)}>${m[3] || u}</a>`); }
    at = m.index + m[0].length;
  }
  if (at < s.length) out.push(s.slice(at));
  return out;
}
const BULLET = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/;
const isRow = (l) => /^\s*\|.*\|\s*$/.test(l || "");
const cells = (l) => l.trim().slice(1, -1).split("|").map((c) => c.trim());
function Said({ text }) {
  const out = [], lines = String(text || "").split("\n");
  for (let i = 0; i < lines.length;) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      const code = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
      i++;
      out.push(html`<pre>${code.join("\n")}</pre>`);
    } else if (isRow(l) && /^[\s|:-]+$/.test(lines[i + 1] || "") && isRow(lines[i + 1])) {
      const head = cells(l), rows = [];
      for (i += 2; isRow(lines[i]); i++) rows.push(cells(lines[i]));
      out.push(html`<div class="ap-table"><table><thead><tr>${head.map((c) => html`<th>${inline(c)}</th>`)}</tr></thead>
        <tbody>${rows.map((r) => html`<tr>${r.map((c) => html`<td>${inline(c)}</td>`)}</tr>`)}</tbody></table></div>`);
    } else if (BULLET.test(l)) {
      const items = [], num = BULLET.exec(l)[1];
      for (let m; i < lines.length && (m = BULLET.exec(lines[i])); i++) items.push(html`<li>${inline(m[2])}</li>`);
      out.push(num ? html`<ol start=${num}>${items}</ol>` : html`<ul>${items}</ul>`);
    } else if (!l.trim()) i++;
    else if (/^#{1,6}\s/.test(l)) { out.push(html`<p><b>${inline(l.replace(/^#+\s*/, ""))}</b></p>`); i++; }
    else {
      const p = [];
      for (; i < lines.length && lines[i].trim() && !/^\s*```|^#{1,6}\s/.test(lines[i]) && !BULLET.test(lines[i]) && !(p.length && isRow(lines[i])); i++) {
        if (p.length) p.push(html`<br />`);
        p.push(...inline(lines[i]));
      }
      out.push(html`<p>${p}</p>`);
    }
  }
  return html`<div class="ap-said notr">${out}</div>`;
}

// ------------------------------------------------------------------ one row of the chat
const arg = (it) => html`<span class="notr">${it.arg}</span>`;
const PAD_TOOLS = {
  pad_status: () => "Looked at what is open in PAD",
  pad_find_calls: () => "Looked up what PAD can do",
  pad_call: (it) => (it.arg ? html`Used PAD: ${arg(it)}` : "Tried to use PAD"),
  pad_answer: () => "Answered a question PAD asked",
  pad_result: () => "Waited for PAD to finish",
  pad_state: (it) => (it.arg ? html`Looked at PAD's page: ${arg(it)}` : "Looked at PAD's pages"),
  pad_search: (it) => (it.arg ? html`Searched PAD for: ${arg(it)}` : "Searched PAD"),
  pad_use_files: () => "Gave PAD files to use",
  pad_log: () => "Read PAD's log",
  pad_help: (it) => (it.arg ? html`Searched PAD's help for: ${arg(it)}` : "Searched PAD's help"),
};
const TOOL_END = { err: "This did not work", gone: "This was not finished" };

function Tool({ it }) {
  const words = it.pad && PAD_TOOLS[it.tool];
  // PAD-2671: a step that read or changed something leads back to it
  const d = it.deed, tab = d && (((state.shell || {}).tabs || []).find((t) => t.ns === d.ns) || {}).label;
  const body = html`<span class="ap-tool-i">${it.state === "run" ? html`<${Spinner} />` : html`<${Icon} name=${it.state === "ok" ? "check" : "x"} title=${TOOL_END[it.state]} />`}</span>
    <span class="ap-tool-t">${words ? words(it) : html`<span class="notr">${it.tool}${it.arg && it.arg !== it.tool ? html` <code>${it.arg}</code>` : null}</span>`}${tab && d.kind === "change" ? html`<${Changed} d=${d} />` : null}</span>`;
  return tab ? html`<button type="button" class=${cx("ap-tool ap-go", it.state)} data-ap-row=${it.id} onClick=${() => call("agentpanel.go", it.id)}
      ...${tip(d.kind === "change" ? "Shows what this step changed, on its tab." : "Opens the tab this step looked at.")}>
      ${body}<span class="ap-where"><span>${tab}</span><${Icon} name="right" /></span></button>`
    : html`<div class=${cx("ap-tool", it.state)} data-ap-row=${it.id}>${body}</div>`;
}

const OWN = new Set(["On", "Off", "Original"]);        // the app's own words among the values: those are translated
const Val = ({ v }) => html`<span class=${OWN.has(v) ? "" : "notr"}>${v || "–"}</span>`;
function Changed({ d }) {
  return html`<span class="ap-chg">${d.n > 1 ? html`<span>${d.n} changes</span>` : html`<span class="notr">${d.label}</span>`}${d.n === 1 && d.was !== d.now
    ? html`<span class="ap-vals">${" "}<${Val} v=${d.was} /> <span class="ap-to">→</span> <${Val} v=${d.now} /></span>` : null}</span>`;
}

const ANSWERED = { yes: "Allowed", no: "Not allowed", gone: "No longer needed" };
function Ask({ it }) {
  const [busy, setBusy] = useState(false);
  const say = (id) => { setBusy(true); call("agentpanel.answer", it.id, id).finally(() => setBusy(false)); };
  if (it.state !== "open") {
    return html`<div class=${cx("ap-tool", it.state === "yes" ? "ok" : "gone")}><${Icon} name=${it.state === "yes" ? "check" : "x"} />
      <span class="ap-tool-t">${it.auto && it.state === "yes" ? "Allowed without asking" : ANSWERED[it.state] || ANSWERED.gone}: <span class="notr">${it.title}</span></span></div>`;
  }
  return html`<div class="ap-ask" role="group" aria-label="The agent asks for permission">
    <b>The agent asks for permission</b>
    <div class="notr">${it.title}</div>
    ${it.detail ? html`<pre class="notr">${it.detail}</pre>` : null}
    <div class="row wrap">${(it.options || []).map((o) => html`<${Button} key=${o.id} size="sm" kind=${o.id === "allow" ? "primary" : ""} disabled=${busy}
      onClick=${() => say(o.id)}>${o.name}<//>`)}
      ${(it.options || []).some((o) => o.yes) ? html`<${Button} size="sm" kind="ghost" disabled=${busy} title="Allows this and everything agents ask for later. PAD checks with you once first."
        onClick=${() => openDialog("agent_allow_all")}>Always allow everything…<//>
      <${Button} size="sm" kind="ghost" disabled=${busy} title="Lets agents work in a folder you pick without asking. They still ask about everything else."
        onClick=${() => openDialog("agent_folders", { ask: it.id })}>Always allow in a folder…<//>` : null}</div></div>`;
}

function Row({ it }) {
  if (it.k === "user") return html`<div class="ap-you notr">${(it.pics || []).length ? html`<div class="ap-pics">${it.pics.map((p, i) => html`<img key=${i} src=${p} alt="Pasted picture" />`)}</div>` : null}${it.text}</div>`;
  if (it.k === "tool") return html`<${Tool} it=${it} />`;
  if (it.k === "ask") return html`<${Ask} it=${it} />`;
  if (it.k === "note") return html`<${Note} kind="warn"><span class="notr">${it.text}</span><//>`;
  return it.text ? html`<${Said} text=${it.text} />` : null;
}

// ------------------------------------------------------------------ first use: which agent
function Pick({ a }) {
  const found = (a.agents || []).filter((x) => x.found), rest = (a.agents || []).filter((x) => !x.found && x.key !== "other");
  const [pick, setPick] = useState(""), [cmd, setCmd] = useState(a.command || "");
  const [looking, setLooking] = useState(false);
  const [told, setTold] = useState(null);           // what the last look brought: the names of the agents it found
  const look = (asked) => {
    setLooking(true); setTold(null);
    call("agentpanel.look").then((names) => asked && setTold(names || [])).finally(() => setLooking(false));
  };
  const point = () => {
    setLooking(true); setTold(null);
    call("agentpanel.point").then((r) => { if (r) { setPick(r.key); setTold(r.names); } }).finally(() => setLooking(false));
  };
  useEffect(() => { look(false); }, []);
  const on = pick || (found[0] || {}).key || "";
  const start = () => call("agentpanel.choose", on, cmd);
  const prog = (found.find((x) => x.key === on) || {}).path;
  const choice = (x) => html`<label class=${cx("ap-choice", on === x.key && "on")} key=${x.key}>
    <input type="radio" name="ap-agent" checked=${on === x.key} onChange=${() => setPick(x.key)} /><span class=${x.key === "other" ? "" : "notr"}>${x.label}</span></label>`;
  return html`<div class="ap-pick">
    <p>Chat with your own AI agent here. It can see what is open in PAD and make changes for you while you watch.</p>
    ${a.kept ? html`<div class="ap-wait ap-kept"><span class="small muted">Your question goes along when you start:</span><span class="ap-wait-t notr">${a.kept}</span>
      <${IconBtn} icon="x" label="Don't ask this" onClick=${() => call("agentpanel.drop_kept")} /></div>` : null}
    ${!(a.agents || []).length ? html`<${Spinner} />` : html`
      <div class="h3">${found.length ? "Agents on this PC" : "No agent was found on this PC"}</div>
      <div class="stack ap-choices" role="radiogroup" aria-label="Agent">${found.map(choice)}${choice({ key: "other", label: "Another agent" })}</div>
      ${on === "other" ? html`<div class="stack ap-other"><label class="small" for="ap-cmd">The command that starts it. The agent has to support the Agent Client Protocol (ACP).</label>
        <div class="field mono"><input id="ap-cmd" type="text" spellcheck="false" autocomplete="off" placeholder="myagent --acp" value=${cmd} onInput=${(e) => setCmd(e.target.value)} /></div></div>` : null}
      <div class="row wrap"><${Button} kind="primary" disabled=${!on || (on === "other" && !cmd.trim())} onClick=${start}>Start chatting<//>
        <${Button} kind="ghost" size="sm" disabled=${looking} onClick=${() => look(true)}>Look again<//>
        <${Button} kind="ghost" size="sm" disabled=${looking} title="Is your agent not in the list? Pick the folder it is installed in and PAD looks there." onClick=${point}>Choose its folder…<//></div>
      <div class="small" role="status">${looking ? html`<${Spinner} />` : !told ? null
        : told.length ? html`<span>Found:</span> <span class="notr">${told.join(", ")}</span>`
          : found.length ? "Looked again. Nothing new was found." : "Looked again. No agent was found."}</div>
      ${a.hint ? html`<${Note} kind="warn">${a.hint}<//>` : null}
      <section class="ap-safe small" aria-label="Your account stays yours">
        <div class="h3"><${Icon} name="lock" /> <span>Your account stays yours</span></div>
        <ul>
          <li>You sign in inside the agent's own program. PAD never asks for your password or key.</li>
          ${prog ? html`<li><span>PAD starts the copy that is already on this PC:</span> <code class="notr">${prog}</code></li>` : null}
          <li>What you write, and what the agent looks up in PAD, goes to the agent's maker. Its prices and terms apply.</li>
          <li>PAD's tools hide the passwords and private links you saved in PAD from the agent.</li>
          <li>PAD keeps the last chat with each agent on this PC only.</li>
        </ul>
        <div class="row wrap"><${Button} size="sm" kind="ghost" onClick=${() => call("agentpanel.open_chats")}>Open the chat folder<//>
          <${Button} size="sm" kind="ghost" onClick=${() => call("agentpanel.delete_chats")}>Delete kept chats…<//></div>
      </section>
      <p class="small muted">Starting lets AI agents control PAD. The agent uses PAD without asking each time. For anything else on this PC it follows your own settings for that agent, and its questions show here.</p>
      <label class="chk wrap-ok small" ...${tip("Agents run commands and change files on this PC without asking you first. Off by default.")}><input type="checkbox" checked=${!!a.allow_all}
        onClick=${(e) => { e.preventDefault(); if (a.allow_all) call("agentpanel.allow_all", false); else openDialog("agent_allow_all"); }} /><span>Always allow everything</span></label>
      <div class="row wrap small"><span class="grow"><span>Folders where agents don't ask:</span> <b class="notr">${(a.folders || []).length}</b></span>
        <${Button} size="sm" title="Shows the folders where agents don't have to ask, to add one or remove one." onClick=${() => openDialog("agent_folders")}>Folders…<//></div>
      ${rest.length ? html`<div class="h3">Others you can install</div>
        <ul class="ap-rest small">${rest.map((x) => html`<li key=${x.key}><a class="notr" href=${x.url} target="_blank" rel="noopener">${x.label}</a></li>`)}</ul>` : null}`}
    <div><${Button} size="sm" kind="ghost" title="Takes the robot button off the top bar. The gear menu brings it back: AI agents, Agent panel." onClick=${() => call("agentpanel.hide_button")}>Hide the robot button<//></div>
  </div>`;
}

// ------------------------------------------------------------------ the chat
const IDEAS = ["How do I put my own song in a game?", "Why did my last build fail?", "Which sounds and videos did I change in this project?", "Make a light show: a slow blue wave across the playfield"];

function useElapsed(since, on) {
  const [, tick] = useState(0);
  useEffect(() => { if (!on) return undefined; const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t); }, [on]);
  const s = on && since ? Math.max(0, Math.floor((Date.now() - since) / 1000)) : 0;
  return s < 60 ? s + " s" : Math.floor(s / 60) + " min " + (s % 60) + " s";
}

function SignIn({ a }) {
  const s = a.signin || {};
  const again = () => call("agentpanel.retry");
  return html`<${Note} kind="warn">
    <b><span class="notr">${s.label}</span> needs you to sign in</b>
    ${s.app ? html`<div>Open the ChatGPT app and sign in there. Then press Try again.</div>` : null}
    ${s.command ? html`<div>${s.app && s.powershell ? "If that does not help, open PowerShell, run this command and sign in there. Then press Try again."
        : s.app ? "If that does not help, open a terminal, run this command and sign in there. Then press Try again."
        : s.powershell ? "Open PowerShell, run this command and sign in there. Then press Try again."
          : "Open a terminal, run this command and sign in there. Then press Try again."}</div>
      <div class="row ap-cmd"><code class="notr">${s.command}</code><${IconBtn} icon="copy" label="Copy the command" onClick=${() => copyText(s.command)} /></div>`
      : html`<div>Sign in to it the way its maker describes. Then press Try again.</div>`}
    ${s.said ? html`<div class="small muted notr">${s.said}</div>` : null}
    <div class="row ap-again"><${Button} size="sm" kind="primary" onClick=${again}>Try again<//></div><//>`;
}

// "Take this to Discord": the words for a post, for the user to read and change. PAD posts nothing.
function DiscordDialog({ close }) {
  const [text, setText] = useState(null), box = useRef(null);
  useEffect(() => { call("agentpanel.discord_post").then((t) => setText(t || "")); }, []);
  const go = () => {
    copyText(text);
    call("shellx.open_discord");
    close();
  };
  return html`<${Modal} title="Take this to Discord" icon="discord" onClose=${close} cls="ap-discord" footer=${html`
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" icon="copy" disabled=${!(text || "").trim()} onClick=${go}>Copy and open Discord<//>`}>
    <p>Read this through and change what you like. Then paste it in the questions channel. PAD posts nothing itself.</p>
    ${text === null ? html`<${Spinner} />` : html`<div class="field"><textarea ref=${box} rows="14" class="notr" aria-label="Your post" value=${text} onInput=${(e) => setText(e.target.value)}></textarea></div>`}
    <p class="small muted">File paths, your account name and private links are left out. Everyone on the PAD Discord can read what you post.</p>
  <//>`;
}
registerDialog("agent_discord", DiscordDialog);

// Always allow everything.  Its yes is asked for here and not by Python, whose questions an agent can answer itself.
function AllowAllDialog({ close }) {
  return html`<${Modal} title="Always allow everything?" icon="warn" onClose=${close} footer=${html`
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" onClick=${() => { call("agentpanel.allow_all", true); close(); }}>Always allow<//>`}>
    <p>Every agent in the agent panel can then run any command and change any file on this PC without asking you.</p>
    <p>It stays on until you turn it off, also after a restart. "Ask me again" in the panel turns it off.</p><//>`;
}
registerDialog("agent_allow_all", AllowAllDialog);

// The folders agents work in without asking.  Browse… only fills the box; Allow folder is the user's yes.
function FoldersDialog({ close, ask }) {
  const a = useNs("agentpanel"), folders = a.folders || [];
  const [path, setPath] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { if (ask) call("agentpanel.folder_of", ask).then((p) => setPath((was) => was || p || "")); }, []);
  const add = async () => {
    setBusy(true);
    const ok = await call("agentpanel.add_folder", path);      // a toast says why when it can't be one
    setBusy(false);
    if (ok) { setPath(""); if (ask) close(); }
  };
  return html`<${Modal} title="Folders agents can work in" icon="folder" onClose=${close} cls="ap-folders" footer=${html`<${Button} onClick=${close}>Close<//>`}>
    <p>Agents in the agent panel can read and change the files in these folders without asking you, and in the folders inside them. They still ask about anything else.</p>
    ${folders.length ? html`<ul class="ap-folder-list">${folders.map((f) => html`<li key=${f}><${Icon} name="folder" /><span class="notr">${f}</span>
      <${Button} size="sm" kind="ghost" title="Agents ask again before they change files in this folder." onClick=${() => call("agentpanel.remove_folder", f)}>Remove<//></li>`)}</ul>`
      : html`<p class="muted">No folders yet.</p>`}
    <div class="row"><div class="field mono grow"><input type="text" spellcheck="false" autocomplete="off" aria-label="Folder to add" placeholder="Folder to add" value=${path}
        onInput=${(e) => setPath(e.target.value)} onKeyDown=${(e) => { if (e.key === "Enter" && path.trim() && !busy) add(); }} /></div>
      <${Button} onClick=${() => call("agentpanel.pick_folder", path).then((p) => p && setPath(p))}>Browse…<//>
      <${Button} kind="primary" disabled=${!path.trim() || busy} onClick=${add}>Allow folder<//></div>
    <p class="small muted">Codex also runs commands without asking. They can read other files on this PC, but can only change files in these folders. Other agents still ask before each command.</p><//>`;
}
registerDialog("agent_folders", FoldersDialog);

let draft = "", draftPics = [];        // kept while the panel is closed
function Compose({ a, access }) {
  const [text, setText] = useState(draft), box = useRef(null);
  const [pics, setPics] = useState(draftPics), [reading, setReading] = useState(0);
  const hold = (change) => { draftPics = change(draftPics); setPics(draftPics); };
  const take = async (data) => {
    setReading((n) => n + 1);
    const p = await call("agentpanel.paste", data);         // a toast says why when it is no picture
    setReading((n) => n - 1);
    if (p) hold((all) => [...all, p]);
  };
  const onPaste = (e) => {
    const cd = e.clipboardData;
    if (!cd || cd.getData("text/plain")) return;             // words go in as words, also when a picture of them comes along
    const files = Array.from(cd.items || []).filter((it) => it.kind === "file" && /^image\//.test(it.type || ""))
      .map((it) => it.getAsFile()).filter(Boolean);
    if (!files.length) { take(""); return; }                 // some webviews hide the picture: PAD looks itself
    e.preventDefault();
    for (const f of files) {
      const rd = new FileReader();
      rd.onload = () => take(String(rd.result || ""));
      rd.readAsDataURL(f);
    }
  };
  const busy = ["starting", "working", "stopping"].includes(a.status);
  const keep = (t) => { draft = t; setText(t); };
  useLayoutEffect(() => {
    const el = box.current;
    if (el) { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight + 2, 180) + "px"; }
  }, [text]);
  useEffect(() => { if (box.current) box.current.focus({ preventScroll: true }); }, []);
  const send = async () => {
    const t = text.trim();
    const mine = pics;
    if (!t && !mine.length || !access || reading) return;
    keep(""); hold(() => []);
    if (!await call("agentpanel.send", t, mine.map((p) => p.id))) { keep(t); hold((all) => [...mine, ...all]); }   // not taken (a toast says why)
  };
  const back = async (m) => { const was = await call("agentpanel.unsend", m.id); if (was) { if (was.text) keep(text ? text + "\n" + was.text : was.text); hold((all) => [...all, ...was.pics]); } if (box.current) box.current.focus(); };
  return html`<div class="ap-compose">
    ${(a.queue || []).map((m) => html`<div class="ap-wait" key=${m.id}><span class="small muted">Next:</span>${(m.pics || []).map((p) => html`<img class="ap-wait-pic" key=${p.id} src=${p.src} alt="Pasted picture" />`)}<span class="ap-wait-t notr">${m.text}</span>
      <${IconBtn} icon="edit" label="Take this message back and change it" onClick=${() => back(m)} /></div>`)}
    ${pics.length || reading ? html`<div class="ap-pics">${pics.map((p) => html`<span class="ap-pic" key=${p.id}><img src=${p.src} alt="Pasted picture" />
      <${IconBtn} icon="x" label="Remove this picture" onClick=${() => hold((all) => all.filter((x) => x.id !== p.id))} /></span>`)}${reading ? html`<${Spinner} />` : null}</div>` : null}
    <div class="ap-box"><textarea ref=${box} rows="1" aria-label="Message to the agent" value=${text} disabled=${!access}
        placeholder=${busy ? "Write the next message" : "Ask, or paste a picture"} onPaste=${onPaste} onInput=${(e) => keep(e.target.value)}
        onKeyDown=${(e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } }}></textarea>
      ${busy ? html`<${IconBtn} icon="stop" cls="ap-stop" label="Stop the agent" disabled=${a.status === "stopping"} onClick=${() => call("agentpanel.stop")} />` : null}
      <${IconBtn} icon="right" cls="ap-send" label="Send" disabled=${!text.trim() && !pics.length || !access || reading > 0} onClick=${send} /></div>
  </div>`;
}

function Chat({ a, access }) {
  const items = a.items || [], log = useRef(null), stick = useRef(true);
  const last = items[items.length - 1] || {};
  const live = a.status === "starting" || a.status === "working" || a.status === "stopping";
  const asks = items.some((x) => x.k === "ask" && x.state === "open");
  const took = useElapsed(a.since, live);
  useLayoutEffect(() => { const el = log.current; if (el && stick.current) el.scrollTop = el.scrollHeight; });
  useEffect(() => { stick.current = true; }, [items.length && last.k === "user" ? last.id : ""]);
  const onScroll = () => { const el = log.current; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; };
  return html`
    <div class="ap-log" ref=${log} onScroll=${onScroll} role="log" aria-label="Chat with the agent" tabindex="0">
      ${!items.length ? html`<div class="ap-empty"><p>Say what you want to know or change. For example:</p>
        ${IDEAS.map((t) => html`<button type="button" class="ap-idea" key=${t} disabled=${!access || live} onClick=${(e) => call("agentpanel.send", e.currentTarget.textContent)}>${t}</button>`)}</div>` : null}
      ${items.map((it) => html`<${Row} key=${it.id} it=${it} />`)}
      ${a.status === "signin" ? html`<${SignIn} a=${a} />` : null}
      ${a.status === "error" ? html`<${Note} kind="err"><b>The agent stopped</b>${a.error ? html`<pre class="notr">${a.error}</pre>` : null}
        <div class="row"><${Button} size="sm" onClick=${() => call("agentpanel.retry")}>Start it again<//></div><//>` : null}
      ${!access ? html`<${Note} kind="warn">AI agents are not allowed to control PAD at the moment.
        <div class="row"><${Button} size="sm" kind="primary" onClick=${() => call("agentpanel.let_in")}>Allow AI agents<//></div><//>` : null}
    </div>
    ${a.allow_all ? html`<div class="ap-free small"><${Icon} name="warn" /><span>Everything is allowed. Agents don't ask first.</span>
      <${Button} size="sm" kind="ghost" title="Turns off Always allow everything. Agents' questions show in the chat again." onClick=${() => call("agentpanel.allow_all", false)}>Ask me again<//></div>` : null}
    ${!a.allow_all && (a.folders || []).length ? html`<div class=${cx("ap-free small", !a.folders_off && "ap-in")}><${Icon} name=${a.folders_off ? "warn" : "folder"} />
      <span>${a.folders_off ? "This agent can't be held to a folder on this PC, so it still asks."
        : a.folders.length === 1 ? html`<span>Agents don't ask in:</span> <b class="notr" ...${tip(a.folders[0])}>${a.folders[0].split(/[\\/]/).pop()}</b>`
          : html`<span>Folders where agents don't ask:</span> <b class="notr">${a.folders.length}</b>`}</span>
      <${Button} size="sm" kind="ghost" title="Shows the folders where agents don't have to ask, to add one or remove one." onClick=${() => openDialog("agent_folders")}>Folders…<//></div>` : null}
    ${live ? html`<div class="ap-live small muted">${asks ? html`<${Icon} name="warn" /><span role="status">Waiting for your answer above</span>`
      : html`<${Spinner} /><span role="status">${a.status === "starting" ? "Starting the agent" : a.status === "stopping" ? "Stopping" : "Working"}</span><span class="notr">${took}</span>`}</div>` : null}
    ${!live && items.some((x) => x.k === "user") ? html`<div class="ap-stuck small muted"><span>Not solved?</span>
      <${Button} size="sm" kind="ghost" icon="discord" title="Makes a short post about this chat for you to read, change and paste in the PAD Discord" onClick=${() => openDialog("agent_discord")}>Take this to Discord<//></div>` : null}
    <${Compose} a=${a} access=${access} />`;
}

export function AgentPanel({ onSize }) {
  const a = useNs("agentpanel"), sx = useNs("shellx");
  const on = !!(a.enabled && a.open);
  resized = onSize;
  useLayoutEffect(() => { onSize(); }, [on]);
  if (!on) return null;
  const who = (a.names || {})[a.agent];
  return html`<${Split} /><aside class="ap" aria-label="Agent panel">
    <div class="ap-head"><${Icon} name="robot" /><b class=${who ? "notr" : ""}>${who || (a.agent ? "Another agent" : "Agent panel")}</b><span class="grow"></span>
      ${a.agent ? html`<${IconBtn} icon="plus" label="New chat" onClick=${() => call("agentpanel.new_chat")} disabled=${!(a.items || []).length} />
        <${IconBtn} icon="gear" label="Agent and privacy" onClick=${() => call("agentpanel.leave")} />` : null}
      <${IconBtn} icon="x" label="Close the agent panel" title="Closes the panel. The agent goes on with what it is doing." onClick=${() => call("agentpanel.show", false)} /></div>
    ${a.agent ? html`<${Chat} a=${a} access=${!!sx.agent_access} />` : html`<${Pick} a=${a} />`}
  </aside>`;
}

// The top bar's button, there while the panel is switched on. A dot: the agent waits for an answer.
export function AgentBtn() {
  const a = useNs("agentpanel");
  if (!a.enabled) return null;
  const asks = !a.open && (a.status === "signin" || (a.items || []).some((x) => x.k === "ask" && x.state === "open"));
  return html`<button type="button" class=${cx("btn ghost sm icon ap-btn", a.open && "on")} aria-pressed=${a.open ? "true" : "false"}
    aria-label="Agent panel" ...${tip(asks ? "The agent is waiting for your answer." : a.agent ? "Opens or closes the chat with your AI agent." : "Chat with your own AI agent inside PAD. Nothing starts until you pick one.")}
    onClick=${() => call("agentpanel.show", !a.open)}><${Icon} name="robot" />${asks ? html`<span class="ap-dot"></span>` : null}</button>`;
}
