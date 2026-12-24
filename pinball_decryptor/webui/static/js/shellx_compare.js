// Project > Compare projects (service ns "shellx", key "compare"; webui/shellx_compare.py).
// Simon, 2026-12-22: two extracted projects side by side, pictures and scenes, with a report.
import { html, useEffect, useMemo, useRef, useState, Button, Field, Select, Seg, Check, Note, Table,
         Icon, Spinner, cx, tip, openMenu, mediaUrl } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { FloatWin, useSingleton } from "./shellx_dialogs.js";

const base = (f) => (f || "").replace(/[\\/]+$/, "").split(/[\\/]/).slice(-2).join(" / ");
const TITLES = { pictures: "Pictures", scenes: "Scenes", themes: "Themes", text: "Text", video: "Videos", audio: "Audio",
  service: "Service menu", modes: "Modes" };
// the first column's heading
const COL = { scenes: "Scene", themes: "What", text: "Line", video: "Video", audio: "Sound", service: "What", modes: "Mode" };
// Simon's words
const REF_NOTE = "* Select an untouched (vanilla) extraction of the original game, with the same version number as the project itself. PAD uses the reference(s) to tell you who made each change. Leave them empty and PAD will still show the differences. Generally, just fill in Reference For (A). Fill in Reference For (B) as well if the two projects are not the same version.";
const PACK_WORDS = { pictures: "picture row", scenes: "scene", themes: "theme row", text: "text row", video: "video",
  audio: "sound row", service: "service menu row", modes: "mode row" };
const ALIKE = { pictures: ["picture", "pictures"], scenes: ["scene", "scenes"], themes: ["part of the themes", "parts of the themes"],
  text: ["line", "lines"], video: ["video", "videos"], audio: ["sound", "sounds"], service: ["option", "options"], modes: ["mode", "modes"] };
const lone = (n) => (n ? " " + n + (n === 1 ? " has" : " have") + " no match in Project A." : "");
const alike = (k, n) => n + " " + ALIKE[k][n === 1 ? 0 : 1] + (n === 1 ? " is" : " are") + " the same.";
const packSays = (p) => p.error || "This is a pack. It holds " + (Object.keys(PACK_WORDS).filter((k) => p.rows[k])
  .map((k) => p.rows[k] + " " + PACK_WORDS[k] + (p.rows[k] === 1 ? "" : "s")).join(", ") || "nothing") + ".";
const NOT_YET = "PAD can't compare this yet.";

function FolderRow({ label, field, value, version, recent, placeholder, title, note, pack }) {
  const [text, setText] = useState(null);
  const send = (t) => { setText(null); call("shellx.compare_set", field, t); };
  return html`<span class="lbl nw" ...${tip(title)}>${label}</span>
    <${Field} value=${text == null ? value || "" : text} onChange=${setText} onCommit=${send} mono placeholder=${placeholder} />
    <span class="small muted nw sxc-ver">${version ? "Game " + version : ""}</span>
    <span class="row sxc-btns">
      ${recent ? html`<${Button} icon="down" title="Projects opened in PAD" disabled=${!recent.length}
        onClick=${(e) => openMenu(e.currentTarget, recent.map((f) => ({ label: base(f), title: f, onClick: () => send(f) })))} />` : null}
      <${Button} drop onClick=${() => { setText(null); call("shellx.compare_browse", field); }}>Browse…<//>
      ${pack !== undefined ? html`<${Button} drop title="Uses a pack saved from this window in place of Project B."
        onClick=${() => { setText(null); call("shellx.compare_open_pack"); }}>Open pack…<//>` : null}
    </span>
    ${pack ? html`<div class="sxc-wide"><${Note} kind=${pack.error ? "warn" : "info"}>${packSays(pack)}<//></div>` : null}
    ${note ? html`<div class="sxc-wide"><${Note} kind="warn">${note}<//></div>` : null}`;
}

function Pair({ row, part, names }) {
  const [got, setGot] = useState(null);
  const want = useRef(null);
  useEffect(() => {
    want.current = row.id;
    setGot(null);
    // held for a moment, so an arrow key kept down draws only the row it stops on
    const t = setTimeout(() => call("shellx.compare_pair", row.id).then((r) => {
      if (want.current === row.id) setGot(r || ["", ""]);
    }), 120);
    return () => clearTimeout(t);
  }, [row.id]);
  const size = (s) => (s ? s[0] + " x " + s[1] : "");
  return html`<div class="sxc-pair">${["Project A", "Project B"].map((w, i) => html`<figure key=${w}>
      <div class="sxc-shot">${!got ? html`<${Spinner} />` : got[i] ? html`<img src=${got[i]} alt=${row.name + ", " + w} />`
        : html`<span class="muted">Not in this project</span>`}</div>
      <figcaption><b>${w}</b>${part === "pictures" && size(i ? row.size_b : row.size_a) ? " (" + size(i ? row.size_b : row.size_a) + ")" : ""}
        <div class="small muted ellip" title=${names[i]}>${names[i]}</div></figcaption></figure>`)}</div>`;
}

// a theme's video look, video or music mode: words, not pictures
function Said({ say }) {
  return html`<div class="sxc-pair">${["Project A", "Project B"].map((w, i) => html`<div key=${w} class="sxc-say"><b>${w}</b>
    <div>${say[i]}</div></div>`)}</div>`;
}

// a video or a sound of both projects, to play
function Media({ row }) {
  const [got, setGot] = useState(null);
  const want = useRef(null);
  const sound = row.kind === "sound";
  useEffect(() => {
    want.current = row.id;
    setGot(null);
    const t = setTimeout(() => call("shellx.compare_media", row.id).then((r) => { if (want.current === row.id) setGot(r || [null, null]); }), 120);
    return () => clearTimeout(t);
  }, [row.id]);
  return html`<div class="sxc-pair">${["Project A", "Project B"].map((w, i) => html`<figure key=${w + row.id}>
      <div class=${cx("sxc-shot", sound && "sxc-snd")}>${!got ? html`<${Spinner} />` : !got[i] ? html`<span class="muted">Not in this project</span>`
        : sound ? html`<audio controls preload="metadata" src=${mediaUrl(got[i].path)}></audio>`
        : got[i].plays ? html`<video controls preload="none" poster=${got[i].poster ? mediaUrl(got[i].poster) : undefined} src=${mediaUrl(got[i].path)}></video>`
        : got[i].poster ? html`<img src=${mediaUrl(got[i].poster)} alt=${row.name + ", " + w} />` : html`<span class="muted">${got[i].note || "No picture"}</span>`}</div>
      <figcaption><b>${w}</b><div class="small muted">${row.say[i]}</div></figcaption></figure>`)}</div>`;
}

function CompareDialog({ close }) {
  const dup = useSingleton("project_compare", close);
  const sx = useNs("shellx");
  const [ready, setReady] = useState(false);
  const [on, setOn] = useState({ pictures: true, scenes: true, themes: true, text: true, video: true, audio: true, service: true, modes: true });
  const [part, setPart] = useState("pictures");
  const [who, setWho] = useState("");
  const [find, setFind] = useState("");
  const [sel, setSel] = useState(null);
  const [widths, setWidths] = useState(null);
  const [ticks, setTicks] = useState({});
  const st = sx.compare;
  const res = st && st.result;
  useEffect(() => {
    if (dup) return undefined;
    call("shellx.compare_open").then((r) => { if (!r) close(); else setReady(true); });
    return () => { call("shellx.compare_close"); };
  }, []);
  const parts = (res && res.parts) || {};
  const cur = parts[part] ? part : Object.keys(parts)[0];
  const all = (cur && parts[cur].rows) || [];
  const rows = useMemo(() => {
    const t = find.trim().toLowerCase();
    return all.filter((r) => (!who || (cur === "themes" ? r.theme === who.slice(1) : who === "?" ? !r.who : r.who === who))
      && (!t || (r.name + " " + (r.theme || "") + " " + (r.where || "") + " " + (r.say || []).join(" ") + " " + r.what + " " + (r.scenes || []).join(" ") + " "
        + (r.details || []).map((d) => d.part + " " + d.text).join(" ")).toLowerCase().includes(t)));
  }, [all, who, find]);
  useEffect(() => { setSel(null); setWho(""); setFind(""); setTicks({}); }, [res]);
  if (dup || !ready || !st) return null;
  const row = rows.find((r) => r.id === sel) || rows[0] || null;
  // a pack holds only what it was made of
  const inPack = (k) => !st.pack || !!st.pack.rows[k.key];
  const picked = st.kinds.filter((k) => k.ready && inPack(k) && on[k.key]).map((k) => k.key);
  const count = (w) => all.filter((r) => (w === "?" ? !r.who : r.who === w)).length;
  const whos = cur === "themes" ? [{ value: "", label: "Every theme (" + all.length + ")" },
    ...[...new Set(all.map((r) => r.theme))].map((t) => ({ value: "=" + t, label: t + " (" + all.filter((r) => r.theme === t).length + ")" }))]
    : res ? [{ value: "", label: "Changed by anyone (" + all.length + ")" },
    ...["here", "there", "both", "game"].map((w) => ({ value: w, label: res.who[w] + " (" + count(w) + ")" })),
    { value: "?", label: "Not known (" + count("?") + ")" }].filter((o) => !o.value || count(o.value)) : [];
  const filtered = !!(who || find.trim());
  const can = rows.filter((r) => !r.no);
  const allOn = can.length > 0 && can.every((r) => ticks[r.id]);
  const ticked = Object.keys(parts).flatMap((k) => parts[k].rows).filter((r) => ticks[r.id]).map((r) => r.id);
  const tickAll = (v) => { const t = { ...ticks }; can.forEach((r) => { t[r.id] = v; }); setTicks(t); };
  const cols = [
    { key: "tick", label: "", width: "34px", render: (r) => html`<span onClick=${(e) => e.stopPropagation()}><${Check} label="" checked=${!!ticks[r.id]}
      disabled=${!!r.no} title=${r.no || "Bring this into Project A."} onChange=${(v) => setTicks({ ...ticks, [r.id]: v })} /></span>` },
    { key: "name", label: COL[cur] || "Picture", width: "minmax(0,1.5fr)", render: (r) => html`<span class="ellip sx-cell" title=${r.name}>${r.name}</span>` },
    { key: "what", label: "Difference", width: "minmax(0,1fr)", render: (r) => html`<span class="small ellip sx-cell" title=${r.what}>${r.what}</span>` },
    cur === "themes" ? { key: "theme", label: "Theme", width: "minmax(0,0.8fr)", render: (r) => html`<span class="small ellip sx-cell" title=${r.theme}>${r.theme}</span>` }
      : { key: "who", label: "Changed by", width: "minmax(0,0.8fr)", render: (r) => html`<span class=${cx("small ellip sx-cell", !r.who && "muted")}>${res.who[r.who] || "Not known"}</span>` },
  ];
  return html`<${FloatWin} title="Compare projects" icon="compare" onClose=${close} cls="sx-compare"
    footer=${html`<${Button} icon="download" disabled=${!res || !rows.length}
        title=${filtered ? "Saves the rows listed now as a web page with pictures." : "Saves every difference as a web page with pictures."}
        onClick=${() => call("shellx.compare_report", filtered ? rows.map((r) => r.id) : null)}>${filtered ? "Save report of these " + rows.length + "…" : "Save report…"}<//>
      <${Button} icon="download" disabled=${!ticked.length || !!sx.job}
        title=${ticked.length ? "Saves the ticked rows of Project B in one file. Merge it into another project later, or on another PC."
          : "Tick the rows to save first."}
        onClick=${() => call("shellx.compare_save_pack", ticked)}>${ticked.length ? "Save pack of " + ticked.length + "…" : "Save pack…"}<//>
      <span class="grow"></span>
      <${Button} icon="undo" disabled=${!st.undo || !!sx.job} title=${st.undo ? "Takes back the merge of " + st.undo + "." : "There is no merge to take back."}
        onClick=${() => call("shellx.compare_undo_merge")}>Undo merge<//>
      <${Button} disabled=${!ticked.length || !!sx.job} title="Brings the ticked rows from Project B into Project A. You are asked first."
        onClick=${() => call("shellx.compare_merge", ticked)}>${ticked.length ? "Merge " + ticked.length + " into (A)…" : "Merge into (A)…"}<//>
      <${Button} kind="primary" disabled=${!st.there || !picked.length || !!sx.job} onClick=${() => call("shellx.compare_run", picked)}>Compare<//>
      <${Button} onClick=${close}>Close<//>`}>
    <div class="sxc-folders">
      <span class="lbl nw">This Project (A)</span><span class="mono small ellip sxc-path" title=${st.here}>${st.here}</span>
      <span class="small muted nw sxc-ver">${st.version_here ? "Game " + st.version_here : ""}</span><span></span>
      <${FolderRow} label="Project To Compare (B)" field="there" value=${st.there} version=${st.version_there} recent=${st.recent} pack=${st.pack || null}
        title="Another extracted project of the same game, or a pack." />
      <${FolderRow} label="Reference For (A) OPTIONAL*" field="stock_here" value=${st.stock_here} version=${st.version_stock_here}
        note=${st.note_here} title="The original game, in the same version as project (A)." />
      <${FolderRow} label="Reference For (B) OPTIONAL*" field="stock_there" value=${st.stock_there} version=${st.version_stock_there}
        note=${st.note_there} placeholder=${st.one ? (st.stock_here ? "Empty: PAD uses Reference For (A)" : "")
          : st.version_there && st.version_here && st.version_there !== st.version_here ? "The versions differ: pick a " + st.version_there + " reference" : ""}
        title="The original game, in the same version as project (B)." />
      <div class="small muted sxc-wide">${REF_NOTE}</div>
    </div>
    <div class="row sxc-kinds"><span class="lbl nw">Compare</span>${st.kinds.map((k) => html`<${Check} key=${k.key} label=${k.label}
      checked=${k.ready && inPack(k) && !!on[k.key]} disabled=${!k.ready || !inPack(k)}
      title=${!k.ready ? k.why || NOT_YET : inPack(k) ? undefined : "This pack has none."}
      onChange=${(v) => setOn({ ...on, [k.key]: v })} />`)}</div>
    ${!res ? html`<div class="empty small sxc-fill">Pick a Project To Compare (B), or open a pack, and press Compare. Comparing changes nothing in either project.</div>` : html`
      <div class="row sxc-bar">
        <${Seg} value=${cur} onChange=${(v) => { setPart(v); setSel(null); setWho(""); }}
          options=${Object.keys(parts).map((k) => ({ value: k, label: TITLES[k] + " (" + parts[k].rows.length + ")" }))} />
        <${Select} value=${who} options=${whos} onChange=${setWho} width=${240} />
        <${Field} value=${find} onChange=${setFind} placeholder="Search" cls="grow" />
      </div>
      <div class="row sxc-bar"><${Check} label=${filtered ? "Tick these " + can.length : "Tick all " + can.length} checked=${allOn} disabled=${!can.length}
          title="Ticks every row listed now that can be merged." onChange=${tickAll} />
        <span class="small muted">${ticked.length ? ticked.length + " ticked to merge into Project A." : "Tick what you want Project A to take from Project B."}</span>
        <span class="grow"></span><span class="small muted">${alike(cur, parts[cur].same)}${parts[cur].unread ? " " + parts[cur].unread + " could not be read." : ""}${lone(parts[cur].lone)}${res.stock || ["themes", "service", "modes"].includes(cur) ? "" : " Add a reference to see who made each change."}</span></div>
      <div class="sxc-body">
        <${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.id} selected=${row && row.id} onSelect=${(r) => setSel(r.id)}
          cls="card sx-fill" resizable widths=${widths} onResize=${setWidths}
          empty=${html`<div class="empty small">${all.length ? "Nothing matches." : parts[cur].same || parts[cur].unread ? "No differences." : "There is nothing here to compare."}</div>`} />
        <div class="card sxc-detail">${row ? html`<div class="h3 ellip" title=${row.name}>${row.name}</div>
          ${cur === "themes" && row.versus ? html`<div class="small muted">Theme ${row.theme} of Project B, compared with ${row.versus}.</div>` : null}
          ${row.sides && row.sides.length ? html`<${Media} row=${row} />` : row.say ? html`<${Said} say=${row.say} />` : html`<${Pair} row=${row} part=${cur} names=${res.names} />`}
          ${row.where ? html`<div class="small muted">${row.where}</div>` : null}
          ${row.say && row.no ? html`<${Note} kind="warn">${row.no}<//>` : null}
          ${cur === "pictures" ? html`<div class="small">${row.what}${row.who ? ". Changed by: " + res.who[row.who] : ""}</div>
            ${row.scenes.length ? html`<div class="small muted">Scenes: ${row.scenes.join(", ")}</div>` : null}`
          : cur === "themes" && row.say || cur === "text" ? null
          : row.say && row.details.length === 1 ? html`<div class="small">${row.details[0].text}.${row.who ? " Changed by: " + res.who[row.who] + "." : ""}</div>` : html`<ul class="sxc-list">${row.details.map((d, i) => html`<li key=${i}><b>${d.part}</b>${d.n > 1 ? " (" + d.n + " alike)" : ""}
              <div class="small">${d.text}${d.who ? html` <span class="muted">· ${res.who[d.who]}</span>` : ""}</div></li>`)}</ul>`}`
          : html`<div class="empty small">Pick a row to see both.</div>`}</div>
      </div>`}
  <//>`;
}
registerDialog("project_compare", CompareDialog);
