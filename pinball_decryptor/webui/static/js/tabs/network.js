// Network (PR #38 review, David's call): what a card does with the owner's home network, each said plainly for
// someone who has never heard of it. The score feed (PAD-1204) moved here from Play options, whose other options
// change how the game plays; its state and actions are the Modes service's (the `modes` namespace). Remote access
// (SSH, PR #38) is this tab's own (the `network` namespace).
import { html, useState, useEffect, useRef, PageHead, Card, Field, Check, Note, Button, Select, Progress, call, cx, tip, Twist, mediaUrl } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { SubHead, SubTiles } from "../core/subpages.js";
import { MoveList } from "../core/movelist.js";
import { ButtonsNeed } from "../core/buttons_need.js";
import { CabinetArt } from "../core/press_art.js";
import { HighScores } from "../core/high_scores.js";
import { MachCloud } from "../core/machine_cloud.js";
import { MachineHealth, HealthCard } from "./machine_health.js";
import { MachineCheck } from "./machine_check.js";
import { GameTimeline } from "./game_timeline.js";
import { LeaguePage } from "./league.js";
import { LivePage } from "./live.js";
import { TrophiesPage } from "./trophies.js";
import { TwitchPage } from "./twitch.js";
import { RoomLights } from "./room_lights.js";
import { finished, raceBoard } from "../core/duelrace.js";
import { AFTER } from "../core/moments.js";
import { t as translated, currentLanguage } from "../core/i18n.js";
import { PlayButton } from "./modes_dialogs.js";
import { Said, ScanCode, LetIn, ScoresHere } from "./home_page.js";

export const css = true;

// David: "I'd like to see the sample API contract for the scores API" - what the machine sends your server after a
// game, and what it expects back (plugins/stern/score_feed.py contract(): the runtime's own format)
function FeedContract({ c }) {
  const [open, setOpen] = useState(false);
  if (!c) return null;
  return html`<div class="net-contract">
    <button type="button" class="net-contract-hd" aria-expanded=${open} onClick=${() => setOpen(!open)}>
      <${Twist} open=${open} /> What your server receives (API contract)</button>
    ${open ? html`<div class="net-contract-bd">
      <div class="lbl">The request, one per game</div>
      <pre class="mono net-pre">${c.request}</pre>
      <div class="lbl">The body, laid out</div>
      <pre class="mono net-pre">${c.body}</pre>
      <div class="lbl">Fields</div>
      <table class="net-fields"><thead><tr><th>Field</th><th>Type</th><th>What it holds</th></tr></thead>
        <tbody>${(c.fields || []).map((f) => html`<tr key=${f.name}><td class="mono">${f.name}</td>
          <td class="muted">${f.type}</td><td>${f.what}</td></tr>`)}</tbody></table>
      <div class="lbl">Your server's answer</div>
      <p class="small">${c.answer}</p>
      ${c.players ? html`<${LiveContract} c=${c.players} />` : null}
      ${c.live ? html`<${LiveContract} c=${c.live} />` : null}
    </div>` : null}
  </div>`;
}

// PAD-1575: the events posted while a game is played ("Also during the game"), each one JSON object like the report
function LiveContract({ c }) {
  return html`<div class="net-live-contract">
    <div class="lbl">${c.title || "Also during the game: one post per event"}</div>
    <table class="net-fields"><thead><tr><th>Event</th><th>When</th></tr></thead>
      <tbody>${(c.events || []).map((e) => html`<tr key=${e.name}><td class="mono">${e.name}</td><td>${e.what}</td></tr>`)}</tbody></table>
    <div class="lbl">An event's body, laid out</div>
    <pre class="mono net-pre">${c.body}</pre>
    <div class="lbl">An event's fields</div>
    <table class="net-fields"><thead><tr><th>Field</th><th>Type</th><th>What it holds</th></tr></thead>
      <tbody>${(c.fields || []).map((f) => html`<tr key=${f.name}><td class="mono">${f.name}</td>
        <td class="muted">${f.type}</td><td>${f.what}</td></tr>`)}</tbody></table>
    <p class="small">${c.answer}</p>
  </div>`;
}

// PAD-1467: how a panel's settings reach a card, said on the panel (David: "explicitly show on each panel if a
// build is required too ... make it obvious how the settings can get to the card: build required, send over remote
// access, etc."): one chip a way, ticked when this panel's settings can go that way, crossed when they cannot.
function Ways({ n, panel }) {
  const list = (n.ways || {})[panel] || [];
  const note = (n.way_notes || {})[panel] || "";
  if (!list.length) return null;
  const build = list.every((w) => !w.on || w.key === "build" || w.key === "send");
  return html`<div class="net-ways" role="group" aria-label="How these settings reach the card">
    <div class="net-ways-hd">${build ? "Needs a build" : "No build needed"}
      <span class="muted small">${build ? " — these settings reach the card only through a build" : " — these settings can also go straight on"}</span></div>
    <div class="net-ways-row">${list.map((w) => html`<span key=${w.key} title=${w.hint}
      class=${cx("net-way", w.on ? "on" : "off")}><span aria-hidden="true">${w.on ? "✓" : "✕"}</span> ${w.label}</span>`)}</div>
    ${note ? html`<span class="small muted">${note}</span>` : null}
  </div>`;
}

// PAD-1467: the two direct routes, for a panel whose settings are only files on the card's system partition
function Direct({ n, kind }) {
  const busy = !!n.direct_busy || n.running;
  const mine = n.direct_for === kind;
  return html`<div class="net-direct">
    <div class="row">
      <${Button} disabled=${busy || !n.card} title=${n.card ? "The card picked under Remote access" : "Put the machine's card in this computer's reader and pick it under Remote access"}
        onClick=${() => call("network.put_on_card", kind)}>Put on the attached card<//>
      <${Button} disabled=${busy || !n.address} title=${n.address ? "Over remote access; the machine restarts" : "Find your machine first"}
        onClick=${() => call("network.put_on_machine", kind)}>Put on my machine now<//>
    </div>
    ${mine && n.direct_busy ? html`<span class="small">${n.direct_busy}…</span>` : null}
    ${mine && n.direct_pct != null ? html`<${Progress} pct=${n.direct_pct} />` : null}
    ${mine ? html`<${Said} text=${n.direct_note} kind=${n.direct_kind} />` : null}
    <span class="small muted">Both put on what is ticked here, and take off what is not, without a build.</span>
  </div>`;
}

// PAD-2695: the sounds of a Spike 1 game's "Send scores?" and initials pages, a row each
function FeedSounds({ rows }) {
  const [asked, setAsked] = useState(0);              // a cancelled file box puts the list back
  const pick = (r, v) => call("modes.set_score_feed_sound", r.kind, v).then(() => setAsked((x) => x + 1));
  return html`<div class="net-sounds">${rows.map((r) => html`<div class="row" key=${r.kind}>
    <span class="lbl">${r.label}</span>
    <${Select} key=${asked} sm value=${r.value} title=${r.tip} label=${r.label} onChange=${(v) => pick(r, v)}
      options=${[{ value: "", label: r.stock }, { value: "file", label: "A file of yours…" }, { value: "none", label: "No sound" }]} />
    ${r.path ? html`<span class="small net-sound-name">${r.name}</span>
      <${PlayButton} path=${r.path} key=${r.name} />
      <${Button} size="xs" kind="ghost" onClick=${() => pick(r, "file")}>Change…<//>` : null}
  </div>`)}</div>`;
}

// PAD-2700: what the playfield's lights do while those pages are up: an effect, its color where it takes one, its speed
function FeedLights({ r }) {
  const set = (field, v) => call("modes.set_score_feed_lights", field, v);
  return html`<div class="net-sounds net-lights"><div class="row">
    <span class="lbl">${r.label}</span>
    <${Select} sm value=${r.effect} title=${r.tip} label=${r.label} onChange=${(v) => set("effect", v)} options=${r.effects} />
    ${r.has_color ? html`<label class="net-color" ...${tip(r.color_tip)}><input type="color" value=${r.color} aria-label="Color"
      onChange=${(e) => set("color", e.target.value)} /></label>` : null}
    ${r.has_speed ? html`<${Select} cls="net-speed" sm value=${r.speed} title=${r.speed_tip} label="Speed"
      onChange=${(v) => set("speed", v)} options=${r.speeds} />` : null}
  </div></div>`;
}

function ScoreFeed({ s, n }) {
  return html`<${Card} cls="net-opt goto-score-feed" title="Score feed">
    <p class="net-does">${s.feed_tip}</p>
    <${Check} checked=${s.feed_on} wrap label="Score feed" onChange=${(v) => call("modes.set_score_feed", v)} />
    ${s.feed_on ? html`<div class="net-field"><span class="lbl">Your server's address</span>
      <${Field} value=${s.feed_url} mono placeholder=${s.feed_placeholder} title=${s.feed_url_tip}
        bad=${s.feed_note_kind === "err"} onChange=${() => {}} onCommit=${(v) => call("modes.set_score_feed", true, v)} /></div>` : null}
    <${Said} text=${s.feed_note} kind=${s.feed_note_kind} />
    ${s.feed_on && s.feed_serial ? html`<div class="row"><${Button} work title=${s.feed_relay_tip}
      disabled=${s.feed_note_kind === "err"} onClick=${() => call("modes.save_score_relay")}>Save the relay program…<//>
      <span class="small muted">For the board or computer beside the machine, with the wiring in its README</span></div>` : null}
    ${s.feed_on && s.feed_initials_label ? html`<${Check} checked=${s.feed_initials} wrap
      label=${s.feed_initials_label} title=${s.feed_initials_tip}
      onChange=${(v) => call("modes.set_score_feed_initials", v)} />` : null}
    ${s.feed_on && s.feed_initials && (s.feed_sounds || []).length ? html`<${FeedSounds} rows=${s.feed_sounds} />` : null}
    ${s.feed_on && s.feed_initials && s.feed_lights ? html`<${FeedLights} r=${s.feed_lights} />` : null}
    ${s.feed_on ? html`<div class="net-live">
      <${Check} checked=${s.feed_live} wrap label=${s.feed_live_label} title=${s.feed_live_tip}
        onChange=${(v) => call("modes.set_score_feed_live", v)} />
      <${Said} text=${s.feed_live_note} kind="" />
      ${s.feed_live && !s.feed_serial ? html`<div class="row"><${Button} work title=${s.feed_overlay_tip}
        onClick=${() => call("modes.save_feed_overlay")}>Save the sample overlay…<//>
        <span class="small muted">For a server of your own. The TV and topper page needs no files</span></div>` : null}
    </div>` : null}
    <${FeedContract} c=${s.feed_contract} />
    ${s.feed_modes || s.feed_serial || isPed(n || {}) ? null : html`<${Ways} n=${n || {}} panel="score_feed" />`}
  <//>`;
}

// PAD-1479: online co-op - machines in different places playing toward one shared goal (plugins/stern/online_coop.py).
// The campaign's design (teams, what counts, regions) is edited here and saved with the project; the campaign file
// is what its server runs and what the other machines' owners load to join.
function OnlineCoop({ n, s }) {
  const o = n.online;
  const [d, setD] = useState(o ? o.design : null);
  const [dirty, setDirty] = useState(false);
  const designKey = o ? JSON.stringify(o.design) : "";
  useEffect(() => { if (o) { setD(o.design); setDirty(false); } }, [designKey]);
  if (!o || !d) return null;
  const lim = o.limits || {};
  const edit = (fn) => { const c = JSON.parse(JSON.stringify(d)); fn(c); setD(c); setDirty(true); };
  const set = (k) => (v) => call("network.online_set", { [k]: v });
  const goal = d.goal || { kind: "score" };
  const unit = goal.kind === "score" ? "points" : (goal.count || "count");
  const teams = (o.teams || []).map((t) => ({ value: t, label: t }));
  return html`<${Card} cls="net-opt goto-online-coop" title="Online co-op">
    <p class="net-does">Machines in different places play toward one shared goal. At the end of every game this
      machine posts its score, and any online counts its modes add to, to the campaign's server, which adds every
      machine's games up for its team and posts the campaign's map to Discord.</p>
    <${Check} checked=${o.on} wrap label="Play in an online co-op campaign" onChange=${(v) => call("network.online_on", v)} />
    <div class="net-field"><span class="lbl">The campaign's server</span>
      <${Field} value=${o.url} mono placeholder=${o.placeholder} bad=${o.on && !o.url}
        title="The server's address: http://, its public IP address, its port. The machine looks no names up and does not do https."
        onChange=${() => {}} onCommit=${set("url")} /></div>
    <div class="net-field"><span class="lbl">Campaign</span>
      <${Field} value=${o.campaign} maxLength=${lim.word} placeholder="Kaiju War" title="The campaign's name, the same on every machine in it (the campaign file has it)"
        onChange=${() => {}} onCommit=${set("campaign")} /></div>
    <div class="net-field"><span class="lbl">This machine's team</span>
      <${Select} value=${o.team} options=${[{ value: "", label: "(pick a team)" }, ...teams]} onChange=${set("team")}
        title="Every game on this machine counts for this team" /></div>
    <div class="net-field"><span class="lbl">This machine's name</span>
      <${Field} value=${o.machine} maxLength=${lim.word} placeholder="Dave's Godzilla LE" title="How the server and the map name this machine"
        onChange=${() => {}} onCommit=${set("machine")} /></div>
    <div class="net-field"><span class="lbl">Join key</span>
      <${Field} value=${o.key} mono maxLength=${lim.key} placeholder="(none)" title="The campaign's join key, when its server asks for one: the server counts no game without it"
        onChange=${() => {}} onCommit=${set("key")} /></div>
    <${Said} text=${o.note} kind=${o.kind} />
    <${Advanced} title="Campaign design: teams, what counts, regions">
      <div class="net-oc-row">
        <span class="lbl">Start from</span>
        ${(o.examples || []).map(([k, t]) => html`<${Button} key=${k} size="sm" onClick=${() => call("network.online_example", k)}>${t}<//>`)}
      </div>
      <div class="net-field"><span class="lbl">Title on the map</span>
        <${Field} value=${d.title} maxLength=${63} onChange=${(v) => edit((c) => { c.title = v; })} /></div>
      <div class="net-oc-row"><span class="lbl">What counts</span>
        <${Select} value=${goal.kind} options=${[{ value: "score", label: "each game's score" }, { value: "count", label: "an online count" }]}
          onChange=${(v) => edit((c) => { c.goal = v === "score" ? { kind: "score" } : { kind: "count", count: (o.counts || [])[0] || "rescued" }; })} />
        ${goal.kind === "count" ? html`<${Field} value=${goal.count} mono width=${150} maxLength=${lim.count} list="net-oc-counts"
          title=${"The name a mode of yours adds to (the Modes tab's Scoring page or a blocks mode's Add to online count)" + ((o.counts || []).length ? ": " + o.counts.join(", ") : "")}
          onChange=${(v) => edit((c) => { c.goal = { kind: "count", count: v }; })} />
          <datalist id="net-oc-counts">${(o.counts || []).map((x) => html`<option key=${x} value=${x} />`)}</datalist>` : null}
      </div>
      <div class="lbl">Teams</div>
      ${(d.teams || []).map((t, i) => html`<div class="net-oc-row" key=${"t" + i}>
        <input type="color" class="net-oc-colour" value=${t.colour} title="The team's color on the map"
          onInput=${(e) => edit((c) => { c.teams[i].colour = e.target.value; })} />
        <${Field} value=${t.name} width=${180} maxLength=${lim.word} onChange=${(v) => edit((c) => { c.teams[i].name = v; })} />
        <${Button} size="sm" title="Remove this team" disabled=${(d.teams || []).length < 2} onClick=${() => edit((c) => { c.teams.splice(i, 1); })}>×<//>
      </div>`)}
      <${Button} size="sm" disabled=${(d.teams || []).length >= lim.teams} onClick=${() => edit((c) => {
        c.teams.push({ name: "Team " + (c.teams.length + 1), colour: (o.colours || [])[c.teams.length % 8] || "#888888" }); })}>Add a team<//>
      <div class="lbl">Regions, taken in this order: the first team to reach a region's target (in ${unit}) takes it</div>
      ${(d.regions || []).map((r, i) => html`<div class="net-oc-row" key=${"r" + i}>
        <${Field} value=${r.name} width=${120} maxLength=${31} onChange=${(v) => edit((c) => { c.regions[i].name = v; })} />
        <${Field} value=${String(r.target)} mono width=${112} title=${"How many " + unit + " take it"}
          onChange=${(v) => edit((c) => { c.regions[i].target = parseInt(String(v).replace(/[^0-9]/g, "") || "0", 10); })} />
        <${Button} size="sm" title="Remove this region" disabled=${(d.regions || []).length < 2} onClick=${() => edit((c) => { c.regions.splice(i, 1); })}>×<//>
      </div>`)}
      <${Button} size="sm" disabled=${(d.regions || []).length >= lim.regions} onClick=${() => edit((c) => {
        const last = c.regions[c.regions.length - 1];
        c.regions.push({ name: "Region " + (c.regions.length + 1), target: last ? last.target * 2 : 1000000 }); })}>Add a region<//>
      <div class="net-oc-row">
        <${Button} kind="primary" size="sm" disabled=${!dirty} onClick=${() => call("network.online_design", d)}>Save the design<//>
        ${dirty ? html`<${Button} size="sm" onClick=${() => { setD(o.design); setDirty(false); }}>Undo changes<//>` : null}
      </div>
    <//>
    <div class="net-oc-row">
      <${Button} size="sm" onClick=${() => call("network.online_save_campaign")}>Save campaign file…<//>
      <${Button} size="sm" onClick=${() => call("network.online_load_campaign")}>Load campaign file…<//>
    </div>
    <${Advanced} title="Run the campaign's server">
      <p class="small">One computer runs the campaign's server for every machine in it: a small cloud server, or a
        computer at home with the port forwarded from the router. It needs a fixed public IPv4 address, because the
        machines look no names up. Save the campaign file, then run (Python 3.9 or newer, with Pillow for the map):</p>
      <pre class="mono net-pre">${o.server}</pre>
      <p class="small muted">The webhook is a Discord channel's (Edit Channel, Integrations, Webhooks). The server posts
        the map there as a region is taken and when the campaign is won; its own page shows the map at any time.</p>
    <//>
    ${s.feed_modes ? null : html`<${Ways} n=${n} panel="score_feed" />`}
  <//>`;
}

// PAD-2604: a Monday as the board's lists say it, "Jan 4" (iso: YYYY-MM-DD, weeks: this many later)
function monday(iso, weeks = 0) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d + 7 * weeks).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

// PAD-2604: a board whose modes take turns, a week each: its name, and the modes in order
function WeeklyBoard({ w, url }) {
  const [title, setTitle] = useState("");
  const [names, setNames] = useState([]);
  const [next, setNext] = useState("");
  const set = names.filter((m) => w.modes.includes(m));
  const left = w.modes.filter((m) => !set.includes(m));
  const pick = left.includes(next) ? next : left[0] || "";
  const up = (i) => setNames(set.map((m, k) => (k === i - 1 ? set[i] : k === i ? set[i - 1] : m)));
  return html`
    <div class="net-field"><span class="lbl">The board's name</span>
      <${Field} value=${title} maxLength=${40} width=${260} placeholder="Friday league" onChange=${setTitle}
        title="The name players see on the board's page" /></div>
    <div class="net-field"><span class="lbl">Modes, a week each</span>
      ${set.length ? html`<${MoveList} class="net-weeks">${set.map((m, i) => html`<div class="net-oc-row net-week" key=${m}>
        <span class="small muted net-week-day">${i ? monday(w.monday, i) : "This week"}</span><span class="grow">${m}</span>
        <${Button} size="sm" disabled=${!i} title="Plays this mode a week earlier" onClick=${() => up(i)}>Move up<//>
        <${Button} size="sm" title="Takes this mode out of the set" onClick=${() => setNames(set.filter((x) => x !== m))}>Remove<//>
      </div>`)}<//>` : null}
      ${left.length && set.length < w.max ? html`<div class="net-oc-row">
        <${Select} value=${pick} options=${left.map((m) => ({ value: m, label: m }))} onChange=${setNext} title="The mode to add to the set" />
        <${Button} size="sm" title="Puts this mode after the others" onClick=${() => setNames([...set, pick])}>Add<//></div>` : null}
      <span class="small muted">The mode changes every Monday. After the last one, the first comes round again.</span></div>
    ${w.left_out.map((m) => html`<p class="small muted" key=${m.name}>${m.name}: ${m.why}</p>`)}
    <div class="net-oc-row"><${Button} size="sm" disabled=${!url.trim() || !title.trim() || set.length < w.min}
      onClick=${() => call("network.boards_start_week", title, set, url)}>Start a weekly board…<//></div>`;
}

// PAD-2293: score boards for shared custom modes (webui/tabs/network_boards.py). A machine's key never reaches the page.
function ModeBoards({ n, s }) {
  const b = n.boards;
  const [mode, setMode] = useState("");
  const [url, setUrl] = useState("");
  const [who, setWho] = useState("");
  const [week, setWeek] = useState(false);
  if (!b) return null;
  const own = b.own;
  const weekly = week && !!b.weekly;
  const pick = b.modes.includes(mode) ? mode : b.modes[0] || "";
  const named = async (fn) => { if (await call(fn, who.trim())) setWho(""); };
  return html`<${Card} cls="net-opt goto-mode-boards" title="Mode boards">
    <p class="net-does">Compares scores in one custom mode between machines. After every game, this machine posts its
      players' best run of the mode to the board. The board keeps each machine's best.</p>
    ${b.joined.length ? html`<${MoveList} class="net-boards">${b.joined.map((j) => html`<div class="net-oc-row net-board" key=${j.id}>
      <span class="grow"><b>${j.title}</b> <span class="small muted">as ${j.machine}, at <span class="mono">${j.url}</span></span>
        ${j.weeks ? html`<br /><span class="small">This week: ${j.weeks[0].mode}. From ${monday(j.weeks[1].from)}: ${j.weeks[1].mode}.</span>` : null}
        ${(j.missing || []).map((m) => html`<br /><span class="small err-ink">${m}</span>`)}
        ${j.why ? html`<br /><span class="small err-ink">${j.why}</span>` : null}</span>
      <${Button} size="sm" title="Stops posting to this board" onClick=${() => call("network.boards_leave", j.id)}>Leave<//>
    </div>`)}<//>` : null}
    <div class="net-oc-row">
      <${Button} disabled=${b.joined.length >= b.max} title="Opens the invite file the board's owner sent you"
        onClick=${() => call("network.boards_join")}>Join a board…<//>
    </div>
    <${Said} text=${b.note} kind=${b.kind} />
    <p class="small muted">Co-op and team games don't count, nor do runs with a handicap or a changed difficulty.
      Everyone needs the same copy of the mode.</p>
    <${Advanced} title="Keep a board for others to join" start=${!!own}>
      ${own ? html`
        <div class="net-oc-row"><span class="grow"><b>${own.title}</b> <span class="small muted">at <span class="mono">${own.url}</span></span></span>
          <${Button} size="sm" onClick=${() => call("network.boards_close")}>Close<//></div>
        ${own.weeks ? html`<div class="net-field"><span class="lbl">Modes, a week each</span>
          ${own.weeks.map((t, i) => html`<div class="net-oc-row net-week" key=${t.from}>
            <span class="small muted net-week-day">${i ? monday(t.from) : "This week"}</span><span class="grow">${t.mode}</span></div>`)}</div>` : null}
        ${own.machines.length ? own.machines.map((m) => html`<div class="net-oc-row" key=${m}><span class="grow">${m}</span>
          <${Button} size="sm" title="Takes this machine and its score off the board" onClick=${() => call("network.boards_remove", m)}>Remove<//></div>`)
          : html`<p class="small muted">No machines on it yet.</p>`}
        <div class="net-field"><span class="lbl">Add a machine</span>
          <div class="net-oc-row"><${Field} value=${who} maxLength=${b.name_max} width=${220} placeholder="Dave's Godzilla LE" onChange=${setWho}
            title="The name the board shows for this machine" />
            <${Button} size="sm" disabled=${!who.trim()} title="Saves a file for that machine's owner to join with"
              onClick=${() => named("network.boards_invite")}>Save an invite…<//>
            <${Button} size="sm" disabled=${!who.trim()} title="Puts the machine you build this project for on the board"
              onClick=${() => named("network.boards_join_own")}>Add my machine<//></div></div>
        ${(own.names || [own.mode]).filter((m) => own.others.includes(m)).map((m) => html`<div class="net-oc-row" key=${m}><span class="small grow">Your copy of ${m} differs from
          the board's.</span><${Button} size="sm" title="Use this when it is the same mode made for another model of the game"
            onClick=${() => call("network.boards_allow", m)}>Count my copy too<//></div>`)}
        <p class="small">The board's server has to be running for scores to arrive. Run this on the computer at that
          address (Python 3.9 or newer, with PAD's code):</p>
        <pre class="mono net-pre">${own.server}</pre>
        <p class="small muted">Keep the board file private: it holds every machine's key. Scores are signed, so nobody
          can post as another machine. A machine's own owner could still send a made-up score. Remove any you don't believe.</p>`
      : html`
        ${b.modes.length ? html`
          ${b.weekly ? html`<${Check} checked=${week} wrap label="A different mode each week"
            title="Makes the board a challenge of the week. The start menu offers one of its modes each week, and every week has its own scores."
            onChange=${setWeek} />` : null}
          ${weekly ? null : html`<div class="net-field"><span class="lbl">Mode</span>
            <${Select} value=${pick} options=${b.modes.map((m) => ({ value: m, label: m }))} onChange=${setMode} title="The mode the board compares" /></div>`}
          <div class="net-field"><span class="lbl">The board's address</span>
            <${Field} value=${url} mono placeholder="http://203.0.113.10:8091/" onChange=${setUrl}
              title="Where the board's server will run: http://, its IP address, its port. Names and https don't work." /></div>`
          : html`<p class="small muted">This game has no custom mode that can have a board yet.</p>`}
        ${weekly && b.modes.length ? html`<${WeeklyBoard} w=${b.weekly} url=${url} />` : null}
        ${b.left_out.map((m) => html`<p class="small muted" key=${m.name}>${m.name}: ${m.why}</p>`)}
        <div class="net-oc-row">
          ${b.modes.length && !weekly ? html`<${Button} size="sm" disabled=${!url.trim()} onClick=${() => call("network.boards_start", pick, url)}>Start a board…<//>` : null}
          <${Button} size="sm" onClick=${() => call("network.boards_open")}>Open a board file…<//>
        </div>`}
    <//>
    ${s.feed_modes ? null : html`<${Ways} n=${n} panel="score_feed" />`}
  <//>`;
}

// PAD-1427: what the friendly path leaves out, folded away (the score feed's API contract does the same)
function Advanced({ title = "Advanced", start = false, children }) {
  const [open, setOpen] = useState(start);
  return html`<div class="net-contract net-adv">
    <button type="button" class="net-contract-hd" aria-expanded=${open} onClick=${() => setOpen(!open)}>
      <${Twist} open=${open} /> ${title}</button>
    ${open ? html`<div class="net-contract-bd">${children}</div>` : null}
  </div>`;
}

// The project's own setting (PR #38): whether a card Written from it carries remote access, and, under Advanced,
// the public keys of the user's own SSH programs
export function ProjectRemote({ n }) {
  const [keys, setKeys] = useState(n.public_keys || "");
  const [enabled, setEnabled] = useState(!!n.enabled);
  const [dirty, setDirty] = useState(false);
  // PAD-2566: keys typed where the project can't keep them (its card is the SD card in the reader, no card picked, no
  // project). The box still takes them: Let them in now needs only the machine. They are not saved by themselves
  // later either, as a saved choice refuses every write straight to a card.
  const [held, setHeld] = useState(false);
  const project = useRef(n.project);
  useEffect(() => {
    const same = project.current === n.project;
    project.current = n.project;
    setEnabled(!!n.enabled);
    if (same && dirty) return;                  // another card picked: what was typed stays
    setKeys(n.public_keys || ""); setDirty(false); setHeld(false);
  }, [n.project, n.source]);
  useEffect(() => {
    setEnabled(!!n.enabled);
    if (!dirty && document.activeElement?.id !== "net-ssh-public-keys") setKeys(n.public_keys || "");
  }, [n.enabled, n.public_keys]);
  const locked = !n.supported || n.running;
  const saved = () => { setDirty(false); setHeld(false); };
  const save = (on, text) => call("network.configure", on, text, n.project);
  useEffect(() => {
    if (!dirty || held || locked) return;
    const timer = setTimeout(() => { save(enabled, keys); saved(); }, 350);
    return () => clearTimeout(timer);
  }, [keys, enabled, dirty, held, locked, n.project]);
  // PAD-1587: a JJP machine gets it with an install the Write tab builds, not with a card
  const jjp = byInstall(n);
  const cards = jjp ? "installs" : "cards";
  return html`<div class="net-sub">
    ${n.project ? html`${!n.supported ? html`<${Note}>${n.reason}<//>` : null}
    <${Check} label=${`Keep remote access on ${cards} I ${jjp ? "build" : "write"} from this project`} checked=${enabled && !n.share}
      disabled=${locked || n.share} wrap onChange=${(on) => { setEnabled(on); save(on, keys); saved(); }} />
    <span class="small muted">${n.share ? "Off while Build for sharing is on."
      : jjp ? "Installing a build without it takes remote access off the machine again."
      : "Writing a card without it takes remote access off the machine again."}</span>
    ${(n.others || []).length ? html`<${Others} n=${n} locked=${locked} />` : null}
    <${Check} label="Build for sharing" checked=${!!n.share} disabled=${n.running} wrap
      onChange=${(on) => call("network.configure_share", on, n.project)} />
    <span class="small muted">For an image you give to someone else. ${jjp ? "An install" : "A card"} with remote
      access on lets this computer into any machine that runs it, so a shared image must not have it: with this
      on, ${cards} and images from this project carry no remote access, and none of this machine's own settings,
      scores or logs.</span>` : null}
    <${Advanced} title="Advanced: let another computer or your own SSH program in">
      <p class="small">This computer needs nothing here: PAD keeps its own key.</p>
      ${n.pad_key ? html`<p class="small"><b>Another computer of yours with PAD:</b> copy this computer's key, paste
        it into this box on the computer that already reaches the machine, and press Let them in now there.</p>
      <div class="row net-send-row">
        <input class="field mono net-padkey" readonly value=${n.pad_key} aria-label="This computer's key"
          onFocus=${(e) => e.target.select()} />
        <${Button} work onClick=${() => call("network.copy_pad_key")}>Copy this computer's key<//>
      </div>` : null}
      <p class="small"><b>Your own SSH program:</b> paste your key's <b>public</b> half below (the line that starts${" "}
        <span class="mono">ssh-ed25519</span>, <span class="mono">ssh-rsa</span> or <span class="mono">ecdsa-</span>),
        one per line, then connect as <span class="mono">root</span> on port 22 at the machine's address.</p>
      <${Note} kind="warn">Anyone with a matching key has full control of the machine. There is no password login.<//>
      <label for="net-ssh-public-keys" class="lbl">Public keys (one per line)</label>
      <textarea id="net-ssh-public-keys" class="field mono net-keys" rows="5" spellcheck="false"
        value=${keys} placeholder="ssh-ed25519 AAAA… my-laptop"
        onInput=${(e) => { setKeys(e.target.value); setDirty(true); setHeld(!n.supported); }}
        onBlur=${() => { if (dirty && !held && !locked) { save(enabled, keys); saved(); } }} />
      ${held && !locked ? html`<div class="row net-send-row">
        <${Button} onClick=${() => { save(enabled, keys); saved(); }}>Save with this project<//></div>` : null}
      <span class="small muted">${held || (!n.supported && !keys.trim())
        ? "Keys typed here are not saved with a project. Press Let them in now to put them on the machine."
        : dirty ? "Saving…" : `Saved with this project and put on the ${jjp ? "install" : "card"} when you ${jjp ? "build" : "Write"} it. Never included in a mod pack you share.`}</span>
      <div class="row net-send-row">
        <${Button} disabled=${!keys.trim() || !n.address || n.running || !!n.direct_busy}
          title=${n.address ? "Adds them to the keys the machine trusts now, over your network. None is taken off, and it does not restart."
            : "Find your machine first"}
          onClick=${() => call("network.keys_on_machine", keys)}>Let them in now<//>
        <span class="small muted">No card to pull: the machine trusts these keys from now on.</span>
      </div>
      ${n.direct_for === "keys" && n.direct_busy ? html`<span class="small">${n.direct_busy}…</span>` : null}
      ${n.direct_for === "keys" ? html`<${Said} text=${n.direct_note} kind=${n.direct_kind} />` : null}
      <${Said} text=${n.key_note} kind=${n.key_kind} />
    <//>
    ${n.error ? html`<p role="alert" class="err-ink">${n.error}</p>` : null}
  </div>`;
}

// PAD-1531: the original lets other computers in (someone else's image, built with remote access on), and a card
// written from a project that never set remote access would keep them
function Others({ n, locked }) {
  const many = n.others.length > 1;
  return html`<${Note} kind="warn">
    <div>The original image lets ${many ? `${n.others.length} other computers` : "another computer"} in over the
      network: <b>${n.others.join(", ")}</b>. Cards you write from this project would let ${many ? "them" : "it"} into
      your machine too. Keep ${many ? "them" : "it"} only if ${many ? "they are" : "it is"} your own (another computer
      of yours with PAD, or your own SSH program).</div>
    <div class="row net-send-row">
      <${Button} disabled=${locked} onClick=${() => call("network.take_others_off", n.project)}>
        Take ${many ? "them" : "it"} off<//>
      <${Button} kind="ghost" disabled=${locked} onClick=${() => call("network.keep_others", n.project)}>
        Keep ${many ? "them, they're" : "it, it's"} mine<//>
    </div>
  <//>`;
}

// PAD-1427 (David: "modify an attached SD card with the push of a button ... they don't have to manually enter
// secrets or keys"): the machine's card in this computer's reader gets remote access in place
// PAD-1587: a JJP machine gets remote access with an install (the Write tab's build, on a USB stick once)
// PAD-2157: a Pinball Brothers, Barrels of Fun, Spooky or American Pinball machine gets it the same way, with the game update the Write tab builds
const byInstall = (n) => ["jjp", "pb", "bof", "spooky", "ap", "dp", "cgc"].includes(n.maker);

// PAD-2383: a Chicago Gaming machine records no games and has no mode log, crash reports, co-op or mode boards, and its
// settings are in a chip
const isCgc = (n) => n.maker === "cgc";

function RemoteAccessJjp({ n }) {
  return html`<${Card} cls="net-opt goto-net-remote" title="Remote access">
    <p class="net-does">${isCgc(n)
      ? "Lets PAD send your changes to the machine over your home network, without making an installer card each time. "
        + "Set it up once: turn it on below, build on the Write tab, and install that build on the machine. There is "
        + "nothing to type: PAD keeps its own key on this computer."
      : `Lets PAD send your changes to the machine over your home network, without making a USB
      stick each time. Set it up once: turn it on below, build on the Write tab, and install that build on the
      machine from a USB stick. There is nothing to type: PAD keeps its own key on this computer.`}</p>
    <${ProjectRemote} n=${n} />
  <//>`;
}

function RemoteAccess({ n }) {
  if (byInstall(n)) return html`<${RemoteAccessJjp} n=${n} />`;
  const cards = n.cards || [];
  const opts = cards.length ? cards.map((c) => ({ value: c.device, label: c.display }))
    : [{ value: "", label: n.cards_state === "detecting" ? "Looking for cards…" : "No card found" }];
  const busy = n.setup_busy || n.running;
  return html`<${Card} cls="net-opt goto-net-remote" title="Remote access">
    <p class="net-does">Lets PAD send your changes to the machine over your home network, without taking the SD
      card out again. Set it up once: put the machine's SD card in this computer's card reader and press the button.
      There is nothing to type: PAD keeps its own key on this computer.</p>
    <label for="net-card" class="lbl">The machine's SD card</label>
    <div class="row net-send-row">
      <${Select} id="net-card" cls="grow" value=${n.card || ""} options=${opts} title=${n.card || ""}
        disabled=${!cards.length || busy} onChange=${(v) => call("network.pick_card", v)} />
      <${Button} icon="refresh" disabled=${busy} onClick=${() => call("network.refresh_cards")}>Refresh<//>
    </div>
    ${n.cards_state === "none" ? html`<span class="small muted">Put the machine's SD card in this computer's card
      reader, then Refresh.</span>` : null}
    <div class="row net-send-row">
      <${Button} kind="primary" disabled=${busy || !n.card} busy=${n.setup_busy} done=${n.setup_kind === "ok"} onClick=${() => call("network.set_up_card")}>
        ${n.setup_busy ? "Setting up…" : "Set up remote access on this card"}<//>
      <${Button} kind="ghost" disabled=${busy} title="Put remote access on a card image file instead, then write it to the card as usual"
        onClick=${() => call("network.set_up_image")}>Use a card image file…<//>
    </div>
    ${n.setup_busy ? html`<${Progress} pct=${n.setup_pct} />` : null}
    <${Said} text=${n.setup_note} kind=${n.setup_kind} />
    <${ProjectRemote} n=${n} />
    <${Ways} n=${n} panel="remote_access" />
  <//>`;
}

// PAD-1397: Send to machine - the machine's address, a check that this computer gets in, and any card image sent
// over (the Write tab's Send to machine builds and sends the project's own changes).  PAD-1427: the machine is
// found by a scan and remembered; typing its address is under Advanced.
function SendToMachine({ n }) {
  const busy = n.running || n.checking || n.scanning;
  const found = n.found || [];
  const machines = n.machines || [];
  // David: "I can have MANY machines on my network": every one found is remembered, and this picks where Send goes
  return html`<${Card} cls="net-opt" title=${machines.length > 1 ? "Your machines" : "Your machine"}>
    <p class="net-does">${n.send_intro}</p>
    ${machines.length > 1 ? html`<div class="net-field">
        <label for="net-machine" class="lbl">Send to</label>
        <${Select} id="net-machine" value=${n.address || ""} disabled=${busy}
          options=${machines.map((m) => ({ value: m.address, label: m.label }))}
          onChange=${(v) => call("network.use_machine", v)} />
        <span class="small muted">Send to machine on the Write tab picks the machine that runs that card's game
          by itself.</span>
      </div>`
      : html`<div class="net-machine">
      ${n.address ? html`<span>Your machine: <b>${n.machine_game || "the machine"}</b> at <span class="mono">${n.address}</span></span>`
        : html`<span class="muted">No machine yet: switch it on, then Find my machine.</span>`}
    </div>`}
    <div class="row net-send-row">
      <${Button} kind=${n.address ? "" : "primary"} icon="search" disabled=${busy} busy=${n.scanning} done=${n.scan_kind === "ok"} onClick=${() => call("network.scan")}>
        ${n.scanning ? "Looking…" : "Find my machine"}<//>
      <${Button} disabled=${busy || !n.address} busy=${n.checking} done=${n.check_kind === "ok"} onClick=${() => call("network.check_connection")}>${n.checking ? "Checking…" : "Check connection"}<//>
      <${Button} kind=${n.address ? "primary" : ""} disabled=${busy || !n.address} title="Pick any card image: a new code version, a custom code card, a multi-boot card or a build"
        onClick=${() => call("network.send_image")}>Send an image to the machine…<//>
    </div>
    ${n.scanning ? html`<${Progress} pct=${n.scan_pct} />` : null}
    <${Said} text=${n.scan_note} kind=${n.scan_kind} />
    ${found.length ? html`<ul class="net-found">
      ${found.map((f) => html`<li key=${f.address} class="muted"><span>${f.line}</span></li>`)}
    </ul>` : null}
    <${Said} text=${n.check} kind=${n.check_kind} />
    <${Advanced} title="Advanced: type the machine's address">
      <label for="net-send-address" class="lbl">The machine's address on your network</label>
      <${Field} id="net-send-address" value=${n.address || ""} mono placeholder="192.168.1.40"
        title="Its IP address or name (192.168.1.40, or 192.168.1.40:2222 for another port). Your router's list of connected devices shows it."
        onChange=${() => {}} onCommit=${(v) => call("network.set_address", v)} />
      ${n.known ? html`<div><${Button} kind="ghost" disabled=${busy} title="If the machine's card was written from scratch, it has a new identity: forget the old one"
        onClick=${() => call("network.forget_machine")}>Forget this machine<//></div>` : null}
    <//>
  <//>`;
}

// PAD-1467: a card whose Wi-Fi program talks to the adapter the current way (core/wifi_card.py). Measured on a
// Godzilla with an AC1200 adapter: the shipped way failed nine joins of nine in 150 s on one access point,
// this one joined at the first attempt, 14 s after it started.
function WifiStartup({ n }) {
  const [enabled, setEnabled] = useState(!!n.wifi_enabled);
  const [band, setBand] = useState(!!n.wifi_band5);
  useEffect(() => { setEnabled(!!n.wifi_enabled); setBand(!!n.wifi_band5); },
    [n.wifi_enabled, n.wifi_band5, n.project, n.source]);
  const locked = !n.wifi_supported || n.running;
  const bandLocked = locked || !enabled || !n.wifi_band5_supported;
  // David: "the wifi panel is also reading as a wall of text ... trim it up and make it legible and clean. we can put
  // extra advanced details behind other ticks": the purpose in a line, the two boxes with a line each, the short
  // comparison, and everything else folded away
  const details = (rows, now) => html`<table class="net-fields net-wifi-details">
    <tbody>${(rows || []).map((r) => html`<tr key=${r[0]}><th scope="row">${r[0]}</th>
      <td class=${r[2] ? "mono" : ""}>${r[1]}</td></tr>`)}
      ${now ? html`<tr><th scope="row">The card you picked has</th><td class="mono">${now}</td></tr>` : null}
    </tbody></table>`;
  return html`<${Card} cls="net-opt goto-net-wifi" title="Wi-Fi">
    <p class="net-does">Makes the machine join your Wi-Fi at the first try, and on 5 GHz if it has an AC1200,
      AC600 or AX900 adapter.</p>
    ${!n.wifi_supported ? html`<${Note}>${n.wifi_reason}<//>` : null}
    ${n.wifi_hint ? html`<span class="small muted">${n.wifi_hint}</span>` : null}
    <div class="net-pick">
      <${Check} label="Use the reliable Wi-Fi start-up on cards I write from this project" checked=${enabled}
        disabled=${locked} wrap
        onChange=${(on) => { setEnabled(on); if (!on) setBand(false); call("network.configure_wifi", on, n.project); }} />
      <span class="small muted">Joins in about 15 seconds instead of minutes. Your network, band and password are
        not changed.</span>
    </div>
    <div class="net-pick">
      ${n.wifi_supported && !n.wifi_band5_supported && n.wifi_band5_reason
        ? html`<${Note}>${n.wifi_band5_reason}<//>` : null}
      <${Check} label="Also use the newer adapter drivers, so the machine can join on 5 GHz" checked=${band}
        disabled=${bandLocked} wrap
        onChange=${(on) => { setBand(on); call("network.configure_wifi", enabled, n.project, on); }} />
      <span class="small muted">For AC1200, AC600 and AX900 adapters, such as TP-Link's Archer TX10UB Nano. Send to
        machine runs several times faster. Needs the box above.</span>
    </div>
    ${n.wifi_compare ? html`<div class="lbl">What each option gets you</div>
      <table class="net-fields net-wifi-compare">
        <thead><tr>${n.wifi_compare.head.map((h, i) => html`<th scope="col" key=${i}>${h}</th>`)}</tr></thead>
        <tbody>${n.wifi_compare.rows.map((r, i) => html`<tr key=${r[0]}
          class=${(i === 0 && !enabled) || (i === 1 && enabled && !band) || (i === 2 && band) ? "net-wifi-yours" : ""}>
          <th scope="row">${r[0]}</th>${r.slice(1).map((c, j) => html`<td key=${j}>${c}</td>`)}</tr>`)}</tbody>
      </table>` : null}
    ${n.wifi_compare ? html`<${Advanced} title="How these were measured">
      <span class="small muted">${n.wifi_compare.note}</span>
      <span class="small muted">Start-up: with <span class="mono">wext</span>, nine tries of nine to join failed
        on one access point; with <span class="mono">nl80211</span> it joined at the first try, 14 to 15 seconds
        after <span class="mono">wpa_supplicant</span> started, on three starts of three.</span>
      <span class="small muted">5 GHz: the shipped driver was dropped on 12 tries of 12; the newer one joined and
        held (channel 40, 80 MHz wide).</span>
    <//>` : null}
    ${n.wifi_adapters ? html`<${Advanced} title="Which adapter do I need for 5 GHz?">
      <table class="net-fields net-wifi-compare">
        <thead><tr>${n.wifi_adapters.head.map((h) => html`<th scope="col" key=${h}>${h}</th>`)}</tr></thead>
        <tbody>${n.wifi_adapters.rows.map((r) => html`<tr key=${r[0]}>
          <th scope="row">${r[0]}</th>${r.slice(1).map((c, j) => html`<td key=${j}>${c}</td>`)}</tr>`)}</tbody>
      </table>
      <span class="small muted">${n.wifi_adapters.note}</span><//>` : null}
    <${Advanced} title="Exactly what it changes on the card: Wi-Fi start-up">
      <span class="small muted">As shipped, the machine starts its Wi-Fi program (<span class="mono">wpa_supplicant</span>)
        with the old <span class="mono">wext</span> driver interface, with which joining often fails and is tried
        again. This starts it with the current one, <span class="mono">nl80211</span>, and keeps${" "}
        <span class="mono">wext</span> as the fallback.</span>
      ${details(n.wifi_details, n.wifi_now)}
    <//>
    <${Advanced} title="Exactly what it changes on the card: 5 GHz driver">
      <span class="small muted">The driver the machine ships for its AC1200 adapter (Realtek RTL8822BU, a 2018
        build) is dropped by a current router the moment it joins on 5 GHz. A newer build of the same Realtek
        driver holds it; the machine then moves to your network's 5 GHz signal when it is in reach, and stays on
        2.4 GHz when it is not. It also adds Realtek's drivers for AC600 and AX900 adapters, which the machine
        does not have, so those can join on 5 GHz too. The drivers are Realtek's own open-source code; their
        source and how they were built are in the app's <span class="mono">resources/wifi</span> and${" "}
        <span class="mono">resources/bluetooth_rtl</span> folders.</span>
      ${details(n.wifi_band_details, n.wifi_band_now)}
    <//>
    <${Ways} n=${n} panel="wifi" />
    <${Direct} n=${n} kind="wifi" />
    ${n.wifi_error ? html`<p role="alert" class="err-ink">${n.wifi_error}</p>` : null}
  <//>`;
}

// PAD-1467: what the machine's own screen shows, over remote access (core/machine_screen.py): one picture, or a
// live view the page server plays as a changing picture (/screen).  David: "the remote screenshot feature is
// actually really useful" and "a 'screen share' live feed ... would be killer".
// the buttons, plain and on the drawn cabinet, and what is in their way
function ServiceButtons({ n }) {
  const off = n.running || !n.address;
  return html`<div class="pa-remote">
    <${CabinetArt} key=${n.address} buttons=${n.buttons_labels || []} press=${n.buttons_press} off=${off} busy=${n.buttons_busy}
      onPress=${(key) => call("network.press_button", key)} />
    <div class="pa-remote-side"><div class="row wrap net-btn-row">
      ${(n.buttons_labels || []).map(([key, label]) => html`<${Button} key=${key}
        disabled=${off || n.buttons_busy} onClick=${() => call("network.press_button", key)}>${label}<//>`)}
    </div>
    <${ButtonsNeed} n=${n} off=${off} /></div>
  </div>`;
}

// PAD-2513: a Chicago Gaming machine has the buttons but no screen view
function MachineButtons({ n }) {
  return html`<${Card} cls="net-opt goto-net-service" title="Service buttons">
    <p class="net-does">Press the machine's coin-door service buttons from here. They work only while the coin door
      is open, as the real ones do. That is also when the machine's coil power is off.</p>
    <${ServiceButtons} n=${n} />
    <span class="small muted">Each press takes a second or two. The machine needs an install made with remote access
      and remote buttons turned on.</span>
  <//>`;
}

// PAD-2373: the other makers' games take Start and the flippers too, and some can't tell if their coin door is open
const RUNTIME_BUTTONS = "the machine's service buttons, Start and flipper buttons";
const takesMore = (n) => !!n.buttons_runtime;

function MachineScreen({ n }) {
  const busy = n.running || n.checking || n.scanning || n.screen_busy;
  const token = encodeURIComponent(new URLSearchParams(location.search).get("t") || "");
  return html`<${Card} cls="net-opt goto-net-screen" title="Machine screen">
    <p class="net-does">See what your machine's own screen shows right now, from here. It only reads the screen:
      the game keeps running and nothing on the machine is changed. It needs remote access on the machine.</p>
    <div class="row">
      <${Button} kind=${n.screen_live ? "" : "primary"} disabled=${busy || n.screen_live || !n.address} busy=${n.screen_busy} done=${n.screen_kind === "ok"}
        onClick=${() => call("network.capture_screen")}>${n.screen_busy ? "Capturing…" : "Capture the screen"}<//>
      ${n.screen_live
        ? html`<${Button} kind="primary" onClick=${() => call("network.stop_live")}>Stop live view<//>`
        : html`<${Button} disabled=${busy || !n.address} onClick=${() => call("network.start_live")}>Live view<//>`}
      <${Button} disabled=${!(n.screen_path || n.screen_live)} work
        onClick=${() => call("network.save_screen")}>Save picture…<//>
      ${n.screen_live || n.screen_recording ? html`<${Button}
        onClick=${() => call("network.record_live", !n.screen_recording)}>${n.screen_recording ? "Stop and save the recording…" : "Record"}<//>` : null}
    </div>
    ${n.screen_live
      ? html`<img class="net-screen" alt="The machine's screen, live"
          src=${"/screen?t=" + token + "&v=" + (n.screen_live_id || 0)} />`
      : n.screen_path
        ? html`<img class="net-screen" alt="The machine's screen" src=${mediaUrl(n.screen_path) + "&v=" + (n.screen_seq || 0)} />`
        : null}
    <${Said} text=${n.screen_note} kind=${n.screen_kind} />
    ${n.buttons_offered ? html`<div class="lbl">Remote buttons</div>
      <${ServiceButtons} n=${n} />
      <span class="small muted">${takesMore(n) ? n.buttons_door
        : "They work only while the coin door is open, as the real ones do. That is also when the machine's coil power is off."} With Live view running a press is immediate; without it each takes a second or two.</span>
      ` : null}
    ${n.screen_small ? html`<span class="small muted">Live view shows up to ${n.screen_small} pictures a second at half size, with no
      sound. Save picture keeps a full-size one. It uses the machine's network and a little of its processor, so
      do not leave it on during a game that matters. It stops when you leave this tab, and by itself after 30
      minutes.</span>` : html`<span class="small muted">Live view shows a few frames a second, up to about 5 on 5 GHz Wi-Fi (measured on a Godzilla LE; less
      on 2.4 GHz), with no sound. It is for setting up and troubleshooting: while it runs it takes most of the machine's Wi-Fi and some of its processor, so do not leave it on during a game that matters. The pictures of the screen cross your home network on a plain connection, as
      Send to machine's big files do. It stops when you leave this tab, and by itself after 30 minutes.</span>`}
  <//>`;
}

// PAD-1467: the remote-buttons choice, with the other things a card can carry (the buttons themselves are under
// the machine's screen)
function RemoteButtonsOption({ n }) {
  const cgc = isCgc(n) || takesMore(n);                  // on with an install only
  return html`<${Card} cls="net-opt goto-net-buttons" title=${cgc ? "Remote buttons in the installs you build" : "Remote buttons on the cards you write"}>
    <p class="net-does">${takesMore(n)
      ? "Lets you press " + RUNTIME_BUTTONS + " from this computer. They go on with the next install you build or send. "
        + "Remote access has to be on as well: the presses travel over it. " + n.buttons_door + " Off by default."
      : cgc
      ? "Lets you press the machine's coin-door service buttons (Back, Minus, Plus, Enter) from this computer. They go on "
        + "with the next install you build or send. Remote access has to be on as well: the presses travel over it."
      : `Lets you press the machine's coin-door service buttons (Back, Minus, Plus, Enter) from this
      computer, under the machine's screen. They work only while the coin door is open, as the real
      ones do.`}</p>
    ${!n.buttons_supported && n.buttons_reason ? html`<${Note}>${n.buttons_reason}<//>` : null}
    ${n.buttons_hint ? html`<span class="small muted">${n.buttons_hint}</span>` : null}
    <${Check} label=${cgc ? "Put remote buttons in installs I build from this project" : "Put remote buttons on cards I write from this project"} checked=${!!n.buttons_enabled}
      disabled=${!n.buttons_supported || n.running} wrap
      onChange=${(on) => call("network.configure_buttons", on, n.project)} />
    <${Advanced} title="Exactly what it changes on the card">
      <table class="net-fields net-wifi-details">
        <tbody>${(n.buttons_details || []).map((r) => html`<tr key=${r[0]}><th scope="row">${r[0]}</th>
          <td class=${r[2] ? "mono" : ""}>${r[1]}</td></tr>`)}
          ${n.buttons_now ? html`<tr><th scope="row">The card you picked has</th><td class="mono">${n.buttons_now}</td></tr>` : null}
        </tbody></table>
    <//>
    <${Ways} n=${n} panel="buttons" />
    ${cgc ? null : html`<${Direct} n=${n} kind="buttons" />`}
    ${n.buttons_error ? html`<p role="alert" class="err-ink">${n.buttons_error}</p>` : null}
  <//>`;
}

// PAD-1467: looking after the machine over remote access (core/machine_care.py): its status, logs, settings and
// scores, a restart, PAD's mode log.  David: "grabbing logs from the machine would be very
// useful. what else?" ... "make all of these".
// PAD-1790: the games the machine recorded by itself, as far as this computer has collected them
const HISTORY_SPANS = [
  { value: "all", label: "With the whole game history" },
  { value: "week", label: "With the last week's games" },
  { value: "day", label: "With the last day's games" },
  { value: "last", label: "With the last game only" },
  { value: "none", label: "Without the game history" },
];

// PAD-2490: the makers whose games PAD's modes write down.  Stern's own recorder also keeps coils, faults and crashes.
const TRACE_MAKERS = ["jjp", "spooky", "pb", "bof", "ap", "dp"];

function GameHistory({ n, off }) {
  const traced = TRACE_MAKERS.includes((n.hist || {}).maker || n.maker);
  useEffect(() => { call("network.history_load"); }, [n.address]);
  const h = n.hist || {};
  const rows = h.rows || [];
  return html`
    <div class="lbl">Game history</div>
    <span class="small muted">${traced ? `The machine records every game it plays, even when this app is closed: each
      switch, ball and score. This computer copies the new games whenever it finds the machine on your network.`
      : `The machine records every game it plays, even when this app is closed: each switch,
      coil and fault. This computer copies the new games whenever it finds the machine on your network.`}</span>
    ${h.summary ? html`<span class="small">${h.summary} ${h.collected || ""}</span>` : null}
    ${rows.length ? html`<div class="care-hist"><table class="net-fields">
      <thead><tr><th>Started</th><th>Length</th><th>Players</th><th>Scores</th><th></th><th></th></tr></thead>
      <tbody>${rows.map((r, i) => html`<tr key=${i} class=${r[5] ? "care-crash" : ""}>
        <td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td><td>${r[3]}</td><td>${r[4]}</td>
        <td>${r[7] ? html`<${Button} size="sm" onClick=${() => call("network.timeline_open_history", r[6])}
          title=${traced ? "Shows this game as a timeline: every switch, ball and mode, on one clock."
            : "Shows this game as a timeline: every switch, coil and mode, on one clock."}>Open<//>` : null}</td></tr>`)}</tbody>
    </table></div>` : null}
    <div class="row">
      <${Button} disabled=${off} onClick=${() => call("network.history_collect")}>Collect now<//>
      <${Button} disabled=${!n.address} onClick=${() => call("network.stats_open")}
        title="Opens the Play statistics tab for this machine: shots made and missed, scores and players.">Play statistics<//>
      <${Button} disabled=${n.running || !n.address} onClick=${() => call("network.open_check", "history")}
        title="Looks for faults in the games this computer collected, and says whether each is most likely PAD's software, the game or the machine.">Check these games<//>
      <${Button} disabled=${!n.address} onClick=${() => call("network.history_open")}>Show the files<//>
      <${Button} onClick=${() => call("network.timeline_open_zip")}
        title="Shows a game from a logs zip as a timeline. The zip can come from any computer.">Open a logs zip…<//>
      ${traced ? null : html`<${Button} onClick=${() => call("network.timeline_open_emulator")}
        title="Shows a game the emulator recorded on this computer as a timeline, and plays it back.">Open an emulator game<//>`}
      <${Button} disabled=${off} onClick=${() => call("network.history_recording", h.recording === false)}
        title=${h.recording === false ? "The machine starts recording its games again."
          : traced ? "The machine stops recording its games the next time the game starts up."
          : "The machine stops recording its games. It still keeps its crash records."}>
        ${h.recording === false ? "Turn recording on" : "Turn recording off"}<//>
      <${Button} disabled=${off} onClick=${() => call("network.history_wipe")}
        title="Deletes every recorded game, on the machine and on this computer.">Wipe…<//>
    </div>
    ${h.recording === false ? html`<span class="small">Recording is off on this machine.</span>` : null}
    ${traced ? null : html`<${MachCloud} n=${n} careOff=${off} />`}`;
}

function MachineCare({ n }) {
  const off = n.running || !!n.care_busy || !n.address;
  const jjp = n.maker === "jjp";
  const cgc = isCgc(n);
  const plain = jjp || cgc;                 // no mode log or one game without PAD's modes
  const records = n.maker === "stern" || TRACE_MAKERS.includes(n.maker);
  return html`<${Card} cls="net-opt goto-net-care" title="Machine care">
    <p class="net-does">${cgc
      ? "Look after your machine from here, over remote access: see how it is doing, collect its logs for a problem report, or restart it."
      : `Look after your machine from here, over remote access: see how it is doing, collect its
      logs for a problem report, keep its settings and high scores safe, or restart it.`}</p>
    <div class="lbl">Status</div>
    <div class="row"><${Button} disabled=${off} busy=${n.care_busy === "Reading the status"} done=${n.care_kind === "ok"} onClick=${() => call("network.machine_status")}>Read the status<//></div>
    ${(n.care_status || []).length ? html`<table class="net-fields net-wifi-details">
      <tbody>${n.care_status.map((r) => html`<tr key=${r[0]}><th scope="row">${r[0]}</th><td>${Array.isArray(r[1])
        ? html`<ul class="care-list">${r[1].map((t) => html`<li key=${t}>${t}</li>`)}</ul>` : r[1]}</td></tr>`)}</tbody>
    </table>` : null}
    <div class="lbl">Logs</div>
    <div class="row">
      <${Button} disabled=${off} onClick=${() => call("network.grab_logs")}>Save the logs…<//>
      ${!records ? null : html`<${Select} sm value=${n.hist_span || "all"} options=${HISTORY_SPANS}
        title="How much of the game history goes in the zip. The whole history can be tens of MB."
        onChange=${(v) => call("network.history_span", v)} />`}
      ${plain ? null : html`<${Button} disabled=${n.running || !n.address}
        onClick=${() => call("network.follow_log", !n.care_following)}>${n.care_following ? "Stop following" : "Follow the mode log"}<//>`}
    </div>
    <span class="small muted">${cgc ? `One zip: the kernel log, the score feed's log and a report of the machine's
      state. It names your network and the machine's addresses; it holds no password.` : jjp ? `One zip: the game's own logs, the system, kernel and display logs, the
      systemd journal and a report of the machine's state. It names your network and the machine's addresses; it
      holds no password. If a game is being played, it waits for the game to end, so the whole game is in the logs.` : `One zip: the system and kernel logs, PAD's mode log, the connectivity logs, the
      game history you pick and a report of the machine's state. It names your Wi-Fi network and the machine's addresses; it holds no
      password. If a game is being played, it waits for the game to end, so the whole game is in the logs.`}</span>
    ${n.care_following || n.care_log ? html`<pre class="net-log">${n.care_log || ""}</pre>` : null}
    ${!records ? null : html`<${GameHistory} n=${n} off=${off} />`}
    <div class="lbl">Settings, audits and high scores</div>
    ${cgc ? html`<span class="small muted">This game keeps them in a chip on its board, not on its card, so there is
      nothing to back up. Sending changes doesn't touch them.</span>` : html`<div class="row">
      <${Button} disabled=${off} onClick=${() => call("network.backup_settings")}>Back up…<//>
      <${Button} disabled=${off} onClick=${() => call("network.restore_settings")}>Restore…<//>
    </div>
    <span class="small muted">${jjp ? "The game keeps them on a small partition of its own that a full install wipes." : "The game keeps them on a small part of the card that writing a whole card wipes."}${" "}
      A backup is a small zip; a restore holds the game for a few seconds and keeps what it replaces on the
      machine once.</span>`}
    ${!(n.scores_makers || []).includes(n.maker) ? null : html`<div class="lbl goto-net-scores">High scores</div>
      <${HighScores} n=${n} mine=${true} off=${off} />`}
    <div class="lbl">Restart</div>
    <div class="row">
      <${Button} disabled=${off} onClick=${() => call("network.restart_game")}>Restart the game<//>
      <${Button} disabled=${off} onClick=${() => call("network.restart_machine")}>Restart the machine<//>
      ${plain ? null : html`<${Button} disabled=${off} onClick=${() => call("network.play_stock_once")}
        title="Restarts the game once without PAD's modes, to see if a fault happens in the stock game too. The modes are back at the next restart.">Play one game with PAD's modes off<//>`}
    </div>
    ${n.care_busy ? html`<span class="small">${n.care_busy}…</span>` : null}
    ${n.care_wait ? html`<div class="row wrap"><span class="small grow">${n.care_wait}</span>
      <${Button} title="Grab the logs now. The ball being played is left out." onClick=${() => call("network.grab_now")}>Grab now<//></div>` : null}
    ${n.care_pct != null ? html`<${Progress} pct=${n.care_pct} />` : null}
    <${Said} text=${n.care_note} kind=${n.care_kind} />
  <//>`;
}

// PAD-2776: the pages go on from an icon by the clock while the window is closed (webui/pages_tray_host.py)
function KeepOn({ n }) {
  const t = n.tray;
  if (!t || !(n.subs || []).some((x) => ["phone", "league", "live", "trophies", "twitch"].includes(x.key))) return null;
  return html`<section class="net-keep goto-net-keep" aria-label="When PAD is closed">
    <${Check} checked=${!!t.on} wrap label="Keep the phone and TV pages on when PAD is closed" onChange=${(v) => call("network.pages_keep", v)}
      title="The phone page, the TV pages, phone alerts, trophies, names, League night and chat votes go on from a small PAD icon by the clock. Off by default." />
    ${t.on ? html`<span class="small muted">To open PAD or stop the pages, use the PAD icon by the clock. After you restart this computer, open PAD once.
      Alerts about machine problems and service, and the power schedule, only work while PAD is open.</span>` : null}
    <${Said} text=${t.note} kind=${t.bad ? "err" : ""} />
  </section>`;
}

// PAD-2292: the phone page (webui/phone_host.py): a code to scan, and what the page needs to be of use
function PhonePage({ n, s }) {
  const p = n.phone || {};
  return html`<${Card} cls="net-opt goto-net-phone" title="Phone page">
      <p class="net-does">Scan a code with your phone and it shows this machine. The page comes from this computer, so the
        phone has to be on the same network. ${(n.tray || {}).on ? "It stays on when PAD is closed." : "It works while PAD is open."}</p>
      <${Check} checked=${!!p.on} wrap label="Turn on the phone page" onChange=${(v) => call("network.phone_set", v)}
        title="Lets a phone on your home network open the page. Off by default. It stays on until you turn it off." />
      ${p.on && p.code ? html`<div class="net-phone">
        <${ScanCode} code=${p.code} />
        <div class="net-phone-side">
          <b>Point your phone's camera at the code</b>
          <span class="mono small net-phone-link">${p.link}</span>
          <div class="row">
            <${Button} onClick=${() => call("network.phone_copy")}>Copy the link<//>
            <${Button} title="Makes a new code and link. Phones that used the old one have to scan again."
              onClick=${() => call("network.phone_new_code")}>New code<//>
          </div>
          <span class=${cx("small", !p.phones && "muted")} role="status">${!p.phones ? "No phone has the page open"
            : p.phones === 1 ? "1 phone has the page open" : `${p.phones} phones have the page open`}</span>
          ${(p.addresses || []).length > 1 ? html`<div class="net-field"><span class="lbl">This computer's address</span>
            <${Select} value=${p.address} options=${p.addresses} onChange=${(v) => call("network.phone_address", v)}
              title="Pick another one if your phone can't open the page." /></div>` : null}
        </div>
      </div>` : null}
      ${p.on ? html`<${Said} text=${p.why} kind="err" />` : null}
      ${p.on ? html`<${LetIn} p=${p} />` : null}
      <span class="small muted">${n.alone ? "Anyone with the code can see the page and type names while they are on your network, so share it like a key."
        : "Anyone with the code can see the page and press the buttons while they are on your network, so share it like a key."}</span>
    <//>
    <${PhoneNeeds} n=${n} s=${s} p=${p} />
    <${PhoneAlerts} n=${n} s=${s} p=${p} />
    <${Players} n=${n} on=${!!(p.on && p.parts && p.parts.scores)} />
    <${ChampionPhotos} n=${n} on=${!!(p.on && p.parts && p.parts.photos)} />`;
}

// PAD-2552: notices on a phone whose page is closed (webui/alerts_host.py), through the free ntfy app
function PhoneAlerts({ n, s, p }) {
  const a = n.alerts || {};
  const tell = (what, ...args) => call("network.alerts_do", what, ...args);
  const kind = (k, label, title) => html`<${Check} checked=${!!a[k]} wrap label=${label} title=${title}
    onChange=${(v) => tell("kind", k, v)} />`;
  return html`<${Card} cls="net-opt goto-net-alerts" title="Phone alerts">
      <p class="net-does">Your phone gets a notice when a score of yours is beaten, a game ends on a new high score, a
        machine has a problem, or it is due for service. It works away from home too, and the phone page can be closed.</p>
      <${Check} checked=${!!a.on} wrap label="Turn on phone alerts" onChange=${(v) => tell("turn", v)}
        title="Sends notices to your phone. Off by default." />
      ${a.on ? html`<div class="net-phone">
        ${a.code ? html`<${ScanCode} code=${a.code} />` : null}
        <div class="net-phone-side">
          <ol class="net-steps">
            <li>Install the free <b>ntfy</b> app on your phone. It needs no account.</li>
            <li>Scan the code with an Android phone. On an iPhone, tap + in the app and type this name:
              <span class="mono net-topic">${a.topic}</span></li>
            <li>Send a test.</li>
          </ol>
          <div class="row">
            <${Button} kind="primary" onClick=${() => tell("test")}>Send a test<//>
            <${Button} onClick=${() => tell("copy")}>Copy the name<//>
            <${Button} title="Makes a new name and code. Phones that used the old one get no more alerts."
              onClick=${() => tell("new_topic")}>New name<//>
          </div>
          <${Said} text=${a.sent} kind=${a.sent_kind} />
        </div>
      </div>
      <div class="net-field"><span class="lbl">Your initials and names</span>
        <${Field} value=${a.mine} width=${280} maxLength=${160} placeholder="DAV, David" onChange=${() => {}}
          onCommit=${(v) => tell("names", v)}
          title="Tells PAD which scores are yours. Put a comma between them." /></div>
      <div class="net-field"><span class="lbl">Send an alert when</span>
        ${kind("beaten", "Someone beats a score of mine", "Compares each game with your best score on that machine. On by default.")}
        ${a.on && a.beaten && !a.mine ? html`<${Said} text="Type your initials above, so PAD knows which scores are yours." kind="" />` : null}
        ${kind("high", "A game ends on a new high score", "Anyone's new high score, yours too. On by default.")}
        ${kind("health", "A machine has a problem",
          "Checks each machine under My machines when it has new games. Tells you once about each problem. On by default.")}
        ${kind("service", "A machine is due for service",
          "Tells you once when a job in a machine's service log is due, such as a clean every 500 plays. On by default.")}</div>
      <div class="lbl">Scores</div>
      <${ScoresHere} n=${n} s=${s} p=${p} off="No scores can arrive yet."
        missing="This game has no score feed yet, so it sends no score alerts." />
      <${Said} text=${a.why} kind="err" />
      ${!p.on ? html`<${LetIn} p=${p} />` : null}` : null}
      <span class="small muted">${(n.tray || {}).on ? "Score alerts come with PAD closed too. Alerts about problems and service come while PAD is open."
        : "Alerts come while PAD is open on this computer; minimized is fine."} They go through ntfy.sh, a
        free service outside your home. It sees the names, scores, games and service jobs in them, and so does anyone you
        give the code or the name to.</span>
    <//>`;
}

// PAD-2466: the photos taken on a phone after a high score (core/champion_photos.py)
function ChampionPhotos({ n, on }) {
  const list = n.champions || [];
  if (!on && !list.length) return null;
  return html`<${Card} cls="net-opt goto-net-photos" title="Champion photos">
      <p class="net-does">After a high score, the phone page offers to take a photo. The machine shows it beside the initials
        and the score between games, while the phone page is on.</p>
      ${list.length ? html`<ul class="champ-list">${list.map((c) => html`<li key=${c.id}>
        ${c.thumb ? html`<img src=${c.thumb} alt="" width="56" height="56" />` : html`<span class="champ-none"></span>`}
        <div class="champ-text"><b>${[c.initials, c.name].filter(Boolean).join(" · ") || "No initials"}</b>
          <span class="champ-points">${c.score}</span><span class="small muted">${c.game}</span></div>
        <${Button} title="Deletes this photo from this computer. The machine stops showing it within a minute."
          onClick=${() => call("network.champion_remove", c.id)}>Remove<//>
      </li>`)}</ul>` : html`<span class="small muted">No photos yet. A card written by an
        older PAD has to be written again first.</span>`}
      <span class="small muted">Photos stay on this computer and your home network. The machine keeps none when it is
        switched off.</span>
    <//>`;
}

// PAD-2655: the people who play here and the handicap that goes to the machine with each name (core/players.py)
const signed = (level) => (level > 0 ? "+" + level : "\u2212" + -level);

function Players({ n, on }) {
  const list = n.players || [];
  const [draft, setDraft] = useState("");
  const [said, setSaid] = useState("");
  const [naming, setNaming] = useState(null);                // {id, name} while a name is being changed
  const enter = (then) => (e) => { if (e.key === "Enter") then(); };
  if (!on && !list.length) return null;
  const add = async () => {
    if (!draft.trim()) return;
    const why = await call("network.player_add", draft);
    setSaid(why);
    if (!why) setDraft("");
  };
  const rename = async () => {
    const why = await call("network.player_rename", naming.id, naming.name);
    setSaid(why);
    if (!why) setNaming(null);
  };
  return html`<${Card} cls="net-opt goto-net-players" title="Players">
      <p class="net-does">${n.players_levels && (n.maker !== "stern" || n.spike1)
        ? "The people who play here. Each one's handicap goes to the machine with their name. It makes your custom modes easier or harder for that player. Tick Handicap on the Play options tab first."
        : n.players_levels
        ? "The people who play here. Each one's handicap goes to the machine with their name, so they don't have to pick it. The machine needs Handicap per player on its card."
        : "The people who play here. Pick them on the phone page before a game, and the machine shows their names."}</p>
      ${list.length ? html`<ul class="champ-list pl-list">${list.map((one) => html`<li key=${one.id}>
        ${one.thumb ? html`<img src=${one.thumb} alt="" width="56" height="56" />` : html`<span class="champ-none pl-face">${[...one.name][0].toUpperCase()}</span>`}
        <div class="champ-text">${naming && naming.id === one.id
          ? html`<div onKeyDown=${enter(rename)}><${Field} value=${one.name} autoFocus selectAll maxLength=${24}
              onChange=${(name) => setNaming({ id: one.id, name })} /></div>`
          : html`<b>${one.name}</b>`}
        </div>
        ${n.players_levels ? html`<div class="pl-level">
          <${Button} title="Makes the game harder for this player." disabled=${one.level <= -3}
            onClick=${() => call("network.player_level", one.id, one.level - 1)}>−<//>
          <span class="pl-now"><b>${one.level ? signed(one.level) : "0"}</b><span class="small muted">${one.level > 0 ? "Easier" : one.level < 0 ? "Harder" : "No handicap"}</span></span>
          <${Button} title="Makes the game easier for this player." disabled=${one.level >= 3}
            onClick=${() => call("network.player_level", one.id, one.level + 1)}>+<//></div>` : null}
        <div class="pl-more">
          ${n.players_levels && one.suggested != null ? html`<span class="pl-suggest"><span class="small">Suggested: ${one.suggested ? signed(one.suggested) : "0"}</span>
            <${Button} title="Worked out from their scores and ball times in Play statistics, next to the others who play the same machine."
              onClick=${() => call("network.player_level", one.id, one.suggested)}>Use it<//></span>` : null}
          ${naming && naming.id === one.id ? html`<${Button} kind="primary" onClick=${rename}>Save<//>`
            : html`<${Button} onClick=${() => setNaming({ id: one.id, name: one.name })}>Rename<//>`}
          <${Button} title="Takes this player off the list. Their photo and their games in Play statistics stay."
            onClick=${() => call("network.player_remove", one.id)}>Remove<//>
        </div>
      </li>`)}</ul>` : html`<span class="small muted">No players yet. Names typed on the phone page are kept here.</span>`}
      <div class="row pl-add">
        <div onKeyDown=${enter(add)}><${Field} value=${draft} placeholder="Name" maxLength=${24} onChange=${setDraft} /></div>
        <${Button} title="Adds this name to the list with no handicap." onClick=${add}>Add player<//>
      </div>
      <${Said} text=${said} kind="err" />
    <//>`;
}

function PhoneNeeds({ n, s, p }) {
  const parts = p.parts || {};
  return html`<${Card} cls="net-opt goto-net-shows" title="What the page shows">
    <div class="lbl">Scores</div>
    <p class="net-does">The machine sends its scores to this computer during a game, and the page shows them.</p>
    <${ScoresHere} n=${n} s=${s} p=${p} off="Turn on the phone page first."
      missing="This game has no score feed yet, so the page shows no scores." />
    ${n.spike1 ? html`<div class="lbl">Names and handicaps</div>
      <p class="net-does">They need one more wire, from the relay back to the machine. The README saved with the relay program shows where it goes.</p>` : null}
    ${parts.screen || parts.buttons ? html`<div class="lbl">${!parts.screen ? "Buttons" : parts.buttons ? "Screen and buttons" : "Screen"}</div>
      ${n.address ? null : html`<p class="net-does">Find your machine on the Remote access page first.</p>`}
      <p class="net-does">${parts.screen
        ? (parts.buttons
          ? (takesMore(n) ? "The page shows the machine's own screen when you ask for it. The buttons need Remote buttons in the install on the machine. " + n.buttons_door
            : "The page shows the machine's own screen when you ask for it. The buttons need Remote buttons on the card, and they work with the coin door open.")
          : "The page shows the machine's own screen when you ask for it.")
        : "The buttons need Remote buttons on the card, and they work with the coin door open."}</p>` : null}
  <//>`;
}

// ---------------------------------------------------------------- the tab and its pages (PAD-2273: "too many things on one
// page ... split into sub-menus like this"). webui/tabs/network.py _subs says which a maker has.
const SUB_DOES = {
  feed: "Sends every game's scores to a server of yours. Joins online co-op campaigns and mode boards.",
  lights: "Smart lights in the room dim, flash and pulse with the game.",
  speaker: "Phones play their music through the machine while nobody is playing it.",
  wifi: "Joins your Wi-Fi at the first try, and on 5 GHz with the right adapter.",
  remote: "Lets this computer reach the machine over your network, and sends it your changes.",
  screen: "Shows what is on the machine's own screen right now.",
  phone: "The scores, the machine's screen and its buttons on a phone in your home. Alerts reach the phone anywhere.",
  league: "Draws the matches, takes the scores from your machines and shows the standings on a TV.",
  live: "A scoreboard for a TV, an overlay for your stream, and your own clips on a screen on top of the machine.",
  trophies: "Goals of your own, with a name and a picture. Players earn them on the machine.",
  twitch: "Viewers of your stream vote in chat on what happens next in the game.",
  care: "How the machine is doing, its logs, its recorded games, and its settings and high scores kept safe.",
};
// PAD-2383: a Chicago Gaming game has no co-op or mode boards, no screen over the network, and keeps its
// settings and scores in a chip
const CGC_DOES = {
  ...SUB_DOES,
  feed: "Sends every game's scores to a server of yours.",
  screen: "Press the machine's coin-door service buttons from this computer.",
  phone: "The machine's scores and its service buttons on a phone in your home, live during a game.",
  care: "How the machine is doing, and its logs.",
};
const SETTINGS = ["feed", "lights", "speaker", "wifi"];          // saved and put on with the card; the rest is done over the network

const S1_DOES = {
  phone: "The machine's scores on a phone in your home, and the names and handicaps of who is playing.",
  league: SUB_DOES.league,
  twitch: SUB_DOES.twitch,
  feed: "Sends every game's scores to a server of yours, through a USB serial adapter.",
  live: "A scoreboard for a TV, an overlay for your stream, and your own clips on a screen on top of the machine.",
  trophies: "Goals of your own, with a name and a picture. Players earn them on the machine.",
};

// PAD-2736: Pedretti's game sends its scores by itself and has no remote access
const isPed = (n) => n.maker === "pedretti";
const PED_DOES = {
  ...S1_DOES,
  feed: "Sends every game's scores to a server of yours.",
};
// PAD-2756: a SAM game sends its scores out of its CPU board's own serial plug
const SAM_DOES = { ...S1_DOES, feed: "Sends every game's scores to a server of yours, through the serial plug on the machine's CPU board." };
// and a Whitestar game out of a spare pin of its driver board
const WHITESTAR_DOES = { ...S1_DOES, feed: "Sends every game's scores to a server of yours, through an unused pin of the machine's driver board." };

const settingsSub = (s, n) => n.whitestar ? "Saved with this project and put in the CPU chip's file when you write it" : n.sam ? "Saved with this project and put in the game file when you write it"
  : isPed(n) ? "Saved with this project and put in the update when you write it"
  : n.alone ? "Saved with this project and put on the card when you write it" : s.feed_modes
  ? "What the machine does on your network by itself. Saved with this game's modes and put on the machine with them"
  : "What the machine does on your network by itself. Saved with this project and put on the card when you write it";
const remoteSub = (n) => byInstall(n)
  ? (isCgc(n) ? "Reach the machine from this computer over your network: send changes, press its service buttons, look after it. Set it up once, with an install"
    : "Reach the machine from this computer over your network: send changes, see its screen, look after it. Set it up once, with an install")
  : "Reach the machine from this computer over your network: send changes, see its screen, look after it. Set it up once, on the card";

const SUB_HEAD = {
  feed: ["Score feed", (n, s) => s.feed_modes
    ? "Where the machine sends its scores. Saved with this game's modes and put on the machine with them."
    : n.whitestar ? "Where the machine sends its scores. Saved with this project and put in the CPU chip's file when you write it."
    : isPed(n) ? "Where the machine sends its scores. Saved with this project and put in the update when you write it."
    : n.sam ? "Where the machine sends its scores. Saved with this project and put in the game file when you write it."
    : "Where the machine sends its scores. Saved with this project and put on the card when you write it."],
  lights: ["Room lights", (n, s) => s.feed_modes
    ? "Smart lights in the room follow the game. Saved with this game's modes and put on the machine with them."
    : "Smart lights in the room follow the game. Saved with this project and put on the card when you write it."],
  speaker: ["Speaker", () => "The machine plays music from your phone while nobody is playing it. Saved with this project and put on the card when you write it."],
  wifi: ["Wi-Fi", () => "How the machine joins your Wi-Fi. Saved with this project and put on the card when you write it."],
  remote: ["Remote access", (n) => byInstall(n)
    ? "Reach the machine from this computer and send it your changes. Set it up once, with an install."
    : "Reach the machine from this computer and send it your changes. Set it up once, on the card."],
  screen: [(n) => isCgc(n) ? "Remote buttons" : "Machine screen", (n) => isCgc(n)
    ? "The machine's service buttons on this computer, over your network. They need remote access on the machine."
    : "The machine's screen on this computer, over your network. It needs remote access on the machine."],
  phone: ["Phone page", () => "A page for your phone with your machine on it. It works on your home network only."],
  league: ["League night", () => "Players, rounds and standings, with the scores sent by the machines on your home network."],
  live: ["TV and topper", () => "Pages for other screens: your machines' live scores, and your own clips on top of the machine. They work on your home network only."],
  trophies: ["Trophies", () => "Goals of your own for the people who play here. This computer gives a trophy to the player who earns it."],
  twitch: ["Twitch chat", () => "Viewers vote in your Twitch chat on what happens next in the game."],
  care: ["Machine care", () => "Look after the machine from this computer, over your network. It needs remote access on the machine."],
};

function Overview({ n, s }) {
  const subs = n.subs || [];
  const settings = subs.filter((x) => SETTINGS.includes(x.key));
  const remote = subs.filter((x) => !SETTINGS.includes(x.key));
  const group = (title, sub, list) => list.length ? html`<section class="net-group" aria-label=${title}>
    <div class="net-group-hd"><b>${title}</b><span class="muted small">${sub}</span></div>
    <${SubTiles} tab="network" subs=${list} does=${n.whitestar ? WHITESTAR_DOES : n.sam ? SAM_DOES : isPed(n) ? PED_DOES : n.relay ? S1_DOES : isCgc(n) ? CGC_DOES : SUB_DOES} />
  </section>` : null;
  return html`
    ${n.offered === false && !n.alone ? html`<${Note}>Remote access is not available for this machine.<//>` : null}
    ${group("Network settings", settingsSub(s, n), settings)}
    ${group(n.sam || n.whitestar ? "On your screens" : n.alone ? "With the scores" : "Remote access", n.sam || n.whitestar ? "What this computer shows of the scores it gets" : n.alone ? "What this computer does with the scores it gets" : remoteSub(n), remote)}
    <${KeepOn} n=${n} />`;
}

// PAD-2725: the duel being played, drawn as on the TV page (core/duelrace.js); the winner takes this display, not the window
const raceWords = (text, ...values) => { let i = 0; return translated(text.replace(/\{\}/g, () => String(values[i++]))); };
const raceDigits = (text) => BigInt(text).toLocaleString(currentLanguage());

function DuelRace({ race }) {
  const host = useRef(null), board = useRef(null), seen = useRef(null), now = useRef(race);
  now.current = race;
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const draw = () => host.current.clientWidth && board.current.update(now.current, { width: host.current.clientWidth, height: 300 });
  useEffect(() => {
    board.current = raceBoard(host.current.firstChild, { t: raceWords, digits: raceDigits, still });
    const size = new ResizeObserver(draw);
    size.observe(host.current);
    return () => { size.disconnect(); board.current.end(); board.current = null; };
  }, []);
  useEffect(() => {
    const was = seen.current;
    seen.current = race;
    draw();
    if (finished(was, race) && !still()) {
      setTimeout(() => board.current && now.current.id === race.id && board.current.finish(race.game, true), AFTER);
    }
  }, [race]);
  return html`<div class="net-race notr" ref=${host}><div></div></div>`;
}

// PAD-2600: two machines of one game race each other (plugins/stern/duel.py). The tick is the Service menu tab's DUEL row.
function Duel({ n }) {
  const d = n.duel;
  if (!d) return null;
  return html`<${Card} cls="net-opt goto-net-duel" title="Duel">
    <p class="net-does">Two machines of the same game race each other, at home or over the internet. Both screens show who is
      ahead during the game, and name the winner at the end. A Pro can play a Premium or an LE.</p>
    <${Check} checked=${d.on} wrap label="Put Duel on the card" onChange=${(v) => call("network.duel_on", v)} />
    ${d.on ? html`<div class="net-field"><span class="lbl">This machine's name</span>
      <${Field} value=${d.name} maxLength=${d.max} placeholder="GARAGE" title="What the other machine's screen calls this one."
        onChange=${() => {}} onCommit=${(v) => call("network.duel_name", v)} /></div>
    <div class="net-field"><span class="lbl">Duel code, for a friend's machine on another network</span>
      <div class="net-duel-code"><${Field} value=${d.code} mono maxLength=${12} placeholder="(none)" title="Two machines with the same code can duel over the internet. Type the code your friend made, or make one and send it to them."
        onChange=${() => {}} onCommit=${(v) => call("network.duel_code", v)} />
      <${Button} onClick=${() => call("network.duel_new_code")} title=${d.code ? "Replaces the code with a new one. Your friend's machine needs the new one too." : "Makes a code to send to your friend."}>Make a code<//></div></div>
    ${d.code ? html`<div class="net-field"><span class="lbl">Relay</span>
      <${Field} value=${d.relay} mono maxLength=${80} placeholder="PAD's own relay" title="The server the two machines meet on. Leave it empty to use PAD's. To use your own, type its address here and on your friend's computer."
        onChange=${() => {}} onCommit=${(v) => call("network.duel_relay", v)} /></div>
    <p class="small muted">During a duel over the internet, this machine's name and its scores go through the relay, which keeps neither.
      Write both cards after you set the code.</p>` : null}
    ${d.note ? html`<${Note} kind="warn">${d.note}<//>` : null}
    <p class="small muted">On both machines, set Duel to On in the operator menu. Then start a game on one, and a game on
      the other while the first is still on ball 1.</p>` : null}
    ${n.duel_race ? html`<${DuelRace} race=${n.duel_race} />` : d.on ? html`<p class="small muted">While two machines play,
      their race is drawn here and on the TV page. It needs the scores of one of them: under Score feed, tick "Also during the game".</p>` : null}
  <//>`;
}

// PAD-2714: the machine as a speaker for a phone's music (webui/tabs/network_speaker.py)
function SpeakerPage({ n }) {
  const r = n.speaker;
  if (!r) return null;
  if (r.missing) return html`<${Card} cls="net-opt goto-net-speaker" title="Speaker"><${Note}>${r.missing}<//><//>`;
  return html`<${Card} cls="net-opt goto-net-speaker" title="Speaker">
    <p class="net-does">The machine shows up as a speaker on your home network. Music from an iPhone, an iPad, a Mac or an
      Android phone plays through its own speakers.</p>
    <${Check} checked=${r.on} wrap label="Play music from a phone on the machine" onChange=${(v) => call("network.speaker_on", v)} />
    ${r.on ? html`<div class="net-field"><span class="lbl">Name on the phone</span>
      <${Field} value=${r.name} maxLength=${r.max} placeholder=${r.shown} title="What phones call the machine in their list of speakers. Leave it empty to use the game's name."
        bad=${r.note_kind === "err"} onChange=${() => {}} onCommit=${(v) => call("network.speaker_name", v)} /></div>
      <${Check} checked=${r.screen} wrap label="Show a light show on the screen while music plays" onChange=${(v) => call("network.speaker_option", "screen", v)} />
      <p class="small muted net-under">Bars and a pinball move to the beat of the music. On by default.</p>
      <${Check} checked=${r.bluetooth} wrap label="Also play over Bluetooth" onChange=${(v) => call("network.speaker_option", "bluetooth", v)} />
      <p class="small muted net-under">Plays any app on the phone, Spotify too, with no home network. The machine needs a USB Bluetooth
        adapter, such as a TP-Link UB500. Off by default.</p>` : null}
    <${Said} text=${r.note} kind=${r.note_kind} />
    ${r.on ? html`<ul class="net-tips small">
      <li><b>iPhone, iPad or Mac:</b> start a song, tap the AirPlay button and pick <b>${r.name || r.shown}</b>.</li>
      <li><b>Android:</b> install an app that plays to DLNA speakers, such as BubbleUPnP. Pick <b>${r.name || r.shown}</b> in the app,
        then start a song there. Spotify can't be sent this way.</li>
      ${r.bluetooth ? html`<li><b>Bluetooth:</b> open the phone's Bluetooth settings, pick <b>${r.name || r.shown}</b>, then play music in any
        app. Anyone near the machine can connect while no game is on. After a game the machine connects to the same phone again.</li>` : null}
      <li><b>One phone at a time:</b> whoever plays first keeps the speaker until they pause or stop.</li>
      <li><b>When a game starts</b> the music stops, and the machine leaves the phone's list. It comes back a few seconds
        after the game. Press play on the phone again.</li>
      <li><b>The volume</b> is the machine's own, and the phone can turn it down. Quiet hours keeps the music quiet too.</li>
      <li><b>There is no password:</b> anyone on your home network can play music on the machine.</li>
    </ul>` : null}
    <${Ways} n=${n} panel="speaker" />
  <//>`;
}

function FeedPage({ n, s }) {
  const feed = !!s.feed_shown && !!(n.project || s.feed_modes);   // PAD-2101: a JJP game's goes with its modes
  if (!feed) {
    return n.online_missing ? html`<${Card} cls="net-opt goto-score-feed" title=${n.alone ? "Score feed" : "Score feed and Online co-op"}>
      <${Note}>${n.online_missing}<//>
      ${n.online_reading && s.reading && s.reading.state === "reading"
        ? html`<${Progress} pct=${s.reading.pct || 0} />` : null}
    <//>` : null;
  }
  if (isCgc(n) || n.alone) return html`<${ScoreFeed} s=${s} n=${n} />`;
  return html`<div class="net-stack"><${ScoreFeed} s=${s} n=${n} /><${ModeBoards} s=${s} n=${n} /><${Duel} n=${n} /></div>
    ${!s.feed_modes || (n.online && n.online.title) ? html`<${OnlineCoop} s=${s} n=${n} />` : null}`;
}

export default function NetworkTab() {
  const n = useNs("network");
  const s = useNs("modes");
  const sub = (n.subs || []).some((x) => x.key === n.sub) ? n.sub : "";
  const head = SUB_HEAD[sub];
  return html`<div class="page net-page">
    ${head ? html`<${SubHead} tab="network" tabLabel="Network" title=${typeof head[0] === "function" ? head[0](n) : head[0]} sub=${head[1](n, s)} />`
      : html`<${PageHead} title="Network" sub=${n.intro} />`}
    ${!head ? html`<${Overview} n=${n} s=${s} />` : html`<div class="net-cards" key=${sub}>
      ${sub === "feed" ? html`<${FeedPage} n=${n} s=${s} />`
        : sub === "lights" ? html`<${RoomLights} n=${n} ways=${s.feed_modes ? null : html`<${Ways} n=${n} panel="room_lights" />`} />`
        : sub === "speaker" ? html`<${SpeakerPage} n=${n} />`
        : sub === "wifi" ? html`<${WifiStartup} n=${n} />`
        : sub === "remote" ? html`<${RemoteAccess} n=${n} /><${SendToMachine} n=${n} />`
        : sub === "screen" ? html`${isCgc(n) ? html`<${MachineButtons} n=${n} />` : html`<${MachineScreen} n=${n} />`}
            ${n.buttons_offered ? html`<${RemoteButtonsOption} n=${n} />` : null}`
        : sub === "phone" ? html`<${PhonePage} n=${n} s=${s} />`
        : sub === "league" ? html`<${LeaguePage} n=${n} s=${s} />`
        : sub === "live" ? html`<${LivePage} n=${n} s=${s} />`
        : sub === "trophies" ? html`<${TrophiesPage} n=${n} s=${s} />`
        : sub === "twitch" ? html`<${TwitchPage} n=${n} s=${s} />`
        : html`${n.health_offered ? html`<${HealthCard} n=${n} />` : null}<${MachineCare} n=${n} />`}
    </div>`}
    ${n.health_open && !n.health_inline ? html`<${MachineHealth} n=${n} />` : null}
    ${n.check_open ? html`<${MachineCheck} n=${n} />` : null}
    ${n.tl && n.tl.open ? html`<${GameTimeline} n=${n} />` : null}
  </div>`;
}
