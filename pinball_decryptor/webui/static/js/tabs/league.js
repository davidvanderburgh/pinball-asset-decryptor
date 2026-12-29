// PAD-2340: League night (webui/league_host.py; the night itself is core/league.py). Setting it up, the matches as the
// scores come in, what had to be put right by hand, and the page for a TV or a phone.
import { html, useState, useRef, useLayoutEffect, Card, Field, Check, Note, Button, Select, call, cx, Twist, Icon } from "../core/ui.js";
import { MoveList } from "../core/movelist.js";
import { moves, travel } from "../core/bracketmove.js";
import { still } from "../core/motion.js";
import { Said, ScanCode, LetIn, ScoresHere } from "./home_page.js";

const go = (what, ...args) => call("network.league_do", what, ...args);
const digits = (text) => BigInt(text).toLocaleString();
const plain = (text) => text.replace(/[\s.,'’]/g, "");            // a score as people type it, without its separators
const count = (n, one, many) => (n === 1 ? one : many.replace("{}", n));

const FORMATS = [
  ["groups", "Match play", "Every round, everyone plays one game in a group of up to four. Places earn points: 7, 5, 3 and 1 in a group of four."],
  ["pairs", "Everyone plays everyone", "Two at a time, until everyone has played everyone else once. A win is one point."],
  ["best", "Best score on each machine", "Everyone plays every machine once. The best score on a machine earns 100 points, the next 90, then 85, 84 and so on."],
  ["knockout", "Knockout", "Two play, the higher score goes on and the other is out. The last one left wins."],
  ["golf", "Pin-golf", "Every machine has a target score. Reach it in as few balls as you can. The fewest balls over all machines wins."],
];
const grows = (g) => g.format === "groups" || g.format === "knockout";       // a machine can join once the night is on

// ---------------------------------------------------------------- a line to add something with
function AddLine({ label, hint, title, onAdd }) {
  const [text, setText] = useState("");
  const add = async () => {
    if (text.trim() && await onAdd(text)) setText("");
  };
  return html`<form class="row lg-add" onSubmit=${(e) => { e.preventDefault(); add(); }}>
    <div class="field grow"><input value=${text} placeholder=${hint} aria-label=${label} maxLength="900"
      spellcheck="false" onInput=${(e) => setText(e.target.value)}
      onPaste=${(e) => {
        // a pasted list keeps its lines: the box has one line and would run the names together
        const got = e.clipboardData.getData("text");
        if (!/[\r\n\t]/.test(got.trim())) return;
        e.preventDefault();
        setText((text ? text + ", " : "") + got.split(/[\r\n\t]+/).map((x) => x.trim()).filter(Boolean).join(", "));
      }} /></div>
    <${Button} type="submit" title=${title} disabled=${!text.trim()}>Add<//>
  </form>`;
}

function Players({ g }) {
  const setup = g.state === "setup", players = g.players || [], phoneNames = g.phone_names || [];
  return html`<${Card} cls="net-opt" title="Players" extra=${html`<span class="muted small">${count(players.filter((p) => !p.out).length, "1 player", "{} players")}</span>`}>
    ${setup || g.format === "groups" ? html`<${AddLine} label="A player's name" hint="Name, or several with commas"
      onAdd=${(text) => go("add_players", text.split(","))} />` : null}
    ${setup && phoneNames.length ? html`<${Button} size="sm" onClick=${() => go("phone_names")}
      title=${`Adds ${phoneNames.join(", ")}.`}>Add the names from the phone<//>` : null}
    ${players.length ? html`<${MoveList} as="ul" class="lg-list">${players.map((p) => html`<li key=${p.id} class=${cx(p.out && "lg-out")}>
        <${Field} sm cls="grow lg-name" value=${p.name} maxLength="24"
          onCommit=${(v) => v.trim() && v !== p.name && go("rename_player", p.id, v)} />
        ${p.out ? html`<span class="muted small">Left</span>
            <${Button} size="sm" onClick=${() => go("return_player", p.id)}>Back in<//>`
          : g.state === "done" ? null
          : html`<${Button} size="sm" kind="ghost" onClick=${() => go("remove_player", p.id)}
              title=${p.started ? `Leaves ${p.name} out of the next rounds. The points stay.` : `Takes ${p.name} off the list.`}
              >${p.started ? "Leaves" : "Remove"}<//>`}
      </li>`)}<//>` : html`<p class="net-does">Add 2 to 32 players. A pasted list works too, one name a line.</p>`}
  <//>`;
}

function Machines({ g, n, s, p }) {
  const [help, setHelp] = useState(false);
  const setup = g.state === "setup", machines = g.machines || [], heard = g.heard || [];
  const open = setup || grows(g);
  const played = new Set((g.all_rounds || []).flat().filter((m) => m.state === "done").map((m) => m.machine_id));
  return html`<${Card} cls="net-opt" title="Machines" extra=${html`<span class="muted small">${count(machines.filter((m) => !m.out).length, "1 machine", "{} machines")}</span>`}>
    <div class="lg-heard" hidden=${!open || !heard.length}><div class="lbl">Heard on your network</div>
      <${MoveList} as="ul" class="lg-list">${heard.map((h) => html`<li key=${h.key}><b class="grow">${h.name}</b>
        <span class="muted small mono">${h.address}</span>
        <${Button} size="sm" onClick=${() => go("add_heard", h.key)}>Add<//></li>`)}<//></div>
    ${open ? html`<${AddLine} label="A machine's name" hint="Or type its name, like Godzilla"
      title="Adds a machine that has not sent a game yet. Its first game is matched by the name."
      onAdd=${(text) => go("add_machine", text)} />` : null}
    ${setup && g.format === "golf" && machines.length ? html`<p class="net-does">Type the score to reach on each machine.</p>` : null}
    ${machines.length ? html`<${MoveList} as="ul" class="lg-list">${machines.map((m) => html`<li key=${m.id} class=${cx(m.out && "lg-out")}>
        <b class="grow">${m.name}</b>
        ${g.format !== "golf" || m.out ? null : played.has(m.id) || g.state === "done"
          ? html`<span class="small muted">Target ${digits(m.target)}</span>`
          : html`<${Field} sm width=${140} cls="lg-target" value=${m.target === "0" ? "" : digits(m.target)} placeholder="Target score" maxLength="26"
              title=${`The score to reach on ${m.name}.`} onCommit=${(v) => plain(v) !== (m.target === "0" ? "" : m.target) && go("set_target", m.id, plain(v))} />`}
        <span class=${cx("small", m.heard ? "ok-ink" : "muted")}>${m.out ? "Taken out" : m.heard ? "Sends its scores" : "Not heard from yet"}</span>
        ${m.out ? html`<${Button} size="sm" onClick=${() => go("return_machine", m.id)}>Back in<//>`
          : g.state === "done" ? null
          : html`<${Button} size="sm" kind="ghost" onClick=${() => go("remove_machine", m.id)}
              title=${setup ? `Takes ${m.name} off the list.` : `For a machine that broke down. Its matches move to the other machines.`}
              >${setup ? "Remove" : "Take out"}<//>`}
      </li>`)}<//>`
      : html`<p class="net-does">${g.on ? "A machine shows up here by itself when a game ends on it."
        : "A machine shows up here by itself when a game ends on it, once League night is on."}</p>`}
    <button type="button" class="net-contract-hd" aria-expanded=${help} onClick=${() => setHelp(!help)}>
      <${Twist} open=${help} /> A machine does not send its scores?</button>
    ${help ? html`<div class="lg-help">
      <p class="net-does">Each machine needs the score feed on its card, set to send to this computer. Do this once for
        every machine: open its project, press the button here, then write the card.</p>
      <${ScoresHere} n=${n} s=${s} p=${p} off="Turn on League night first."
        missing="The game that is open has no score feed yet. Its scores can be typed in." />
    </div>` : null}
  <//>`;
}

// ---------------------------------------------------------------- before the night
function Setup({ g }) {
  const [rounds, matches] = g.length || [0, 0];
  const players = (g.players || []).length, machines = (g.machines || []).length;
  const golf = g.format === "golf", aimless = golf && (g.machines || []).some((m) => m.target === "0");
  const lacks = players < 2 ? "Add at least 2 players to start." : !machines ? "Add at least 1 machine to start."
    : aimless ? "Type a target score for every machine to start." : "";
  return html`<${Card} cls="net-opt" title="Format">
    <div class="lg-formats" role="radiogroup" aria-label="Format">${FORMATS.map(([key, name, does]) => html`
      <button type="button" key=${key} role="radio" aria-checked=${g.format === key} class=${cx("lg-format", g.format === key && "on")}
        onClick=${() => go("set_format", key)}><b>${name}</b><span>${does}</span></button>`)}</div>
    ${g.format === "groups" ? html`<div class="row"><span class="lbl">Rounds</span>
      <${Select} sm width=${80} value=${String(g.rounds_wanted)} onChange=${(v) => go("set_rounds", Number(v))}
        options=${Array.from({ length: 20 }, (_, i) => String(i + 1))} /></div>` : null}
    ${golf ? html`<div class="row"><span class="lbl">Balls in a game</span>
      <${Select} sm width=${80} value=${String(g.golf_balls)} onChange=${(v) => go("set_balls", Number(v))}
        options=${Array.from({ length: 10 }, (_, i) => String(i + 1))} /></div>
      <p class="net-does">${`A target that is not reached counts as ${g.golf_balls + 1} balls.`} The app counts the balls itself
        if the score feed also sends during the game.</p>` : null}
    ${!lacks ? html`<p class="net-does">${count(rounds, "1 round", "{} rounds")}, ${count(matches, "1 game", "{} games")} in all.
        The app draws who plays where, and in what order.</p>`
      : html`<p class="net-does">${lacks}</p>`}
    <div class="row"><${Button} kind="primary" disabled=${!!lacks} onClick=${() => go("start")}>Start the night<//></div>
  <//>`;
}

// ---------------------------------------------------------------- one match
const balls = (p) => (p.missed ? "Missed" : p.balls ? count(p.balls, "1 ball", "{} balls") : "");

function TypeScores({ m, g, done }) {
  const golf = g.format === "golf";
  const [texts, setTexts] = useState(m.players.map((p) => (golf ? (p.missed ? "0" : p.balls ? String(p.balls) : "")
    : m.state === "done" ? p.score : "")));
  const put = (i, v) => setTexts(texts.map((x, j) => (j === i ? v : x)));
  const save = async (e) => {
    e.preventDefault();
    const scores = texts.map(plain).map((x) => (/^\d+$/.test(x) ? Number(x) : null));
    if (await go("type_scores", m.id, scores)) done();
  };
  return html`<form class="lg-type" onSubmit=${save}>
    ${m.players.map((p, i) => html`<label key=${p.id}><span>${p.name}</span>
      ${golf ? html`<${Select} sm label=${p.name} value=${texts[i]} onChange=${(v) => put(i, v)}
          options=${[{ value: "", label: "Balls…", disabled: true }, ...Array.from({ length: g.golf_balls }, (_, n) =>
            ({ value: String(n + 1), label: count(n + 1, "1 ball", "{} balls") })), { value: "0", label: "Missed" }]} />`
        : html`<div class="field sm"><input inputmode="numeric" value=${texts[i]} autofocus=${i === 0}
            onInput=${(e) => put(i, e.target.value)} /></div>`}</label>`)}
    <div class="row"><${Button} size="sm" kind="primary" type="submit" disabled=${golf && texts.includes("")}>Save<//>
      <${Button} size="sm" onClick=${done}>Cancel<//>
      ${m.state === "done" ? html`<${Button} size="sm" kind="ghost" onClick=${() => { go("clear_scores", m.id); done(); }}
        title="Takes the scores out, so the next game on the machine counts for this match.">Play it again<//>` : null}</div>
  </form>`;
}

const SAYS = { playing: "Playing now", up: "Up now", waiting: "Waiting for players", done: "Done" };

function Match({ m, g }) {
  const [typing, setTyping] = useState(false);
  const golf = g.format === "golf";
  const elsewhere = (g.machines || []).filter((x) => !x.out && x.id !== m.machine_id);
  const said = m.state === "playing" && m.ball ? `Ball ${m.ball}` : m.state === "done" && m.by === "hand" ? "Typed in" : SAYS[m.state];
  return html`<div class=${cx("lg-match", m.state)}>
    <div class="lg-match-hd"><b class="grow">${m.machine}</b>
      <span class=${cx("chip sm", (m.state === "playing" || m.state === "up") && "acc")}>${said}</span></div>
    ${golf ? html`<div class="small muted lg-aim">Target ${digits(m.target)}</div>` : null}
    ${typing ? html`<${TypeScores} m=${m} g=${g} done=${() => setTyping(false)} />` : html`
      ${m.players.map((p, i) => html`<div key=${p.id} class=${cx("lg-line", p.up && "now", p.won && "won")}>
        <span class="muted">${i + 1}</span><span class="grow ellip">${p.name}</span>
        <b class="lg-score">${p.score ? digits(p.score) : "–"}</b>${golf
          ? html`<span class="lg-got golf">${balls(p)}</span>` : html`<span class="lg-got">${p.points ? `+${p.points}` : ""}</span>`}</div>`)}
      <div class="row lg-acts"><${Button} size="sm" kind="ghost" onClick=${() => setTyping(true)}
          >${m.state === "done" ? "Correct" : golf ? "Type the balls" : "Type the scores"}<//>
        ${m.state !== "done" && g.format !== "best" && !golf && elsewhere.length ? html`<${Select} sm value="" title="Plays this match on another machine."
          onChange=${(v) => v && go("move_match", m.id, Number(v))}
          options=${[{ value: "", label: "Move to…" }, ...elsewhere.map((x) => ({ value: String(x.id), label: x.name }))]} />` : null}</div>`}
  </div>`;
}

function Other({ o, g }) {
  const names = (m) => m.players.map((p) => p.name).join(", "), golf = g.format === "golf";
  // in pin-golf another machine has another target
  const fits = (g.all_rounds || []).flat().filter((m) => m.players.length === o.scores.length
    && (!golf || (o.balls && m.machine === o.machine)));
  const [to, setTo] = useState("");
  const wanted = fits.some((m) => String(m.id) === to) ? to
    : String((fits.find((m) => m.state !== "done" && m.machine === o.machine) || fits.find((m) => m.state !== "done") || fits[0] || {}).id || "");
  return html`<div class="lg-other"><div class="row"><b>${o.machine}</b><span class="lg-score">${o.scores.map(digits).join("  ·  ")}</span></div>
    <span class="small muted">${o.why}</span>
    ${golf && o.balls ? html`<span class="small">${o.balls.map((n) => balls({ balls: n, missed: !n })).join("  ·  ")}</span>` : null}
    <div class="row">${fits.length ? html`<${Select} sm cls="grow" value=${wanted} onChange=${setTo} title="The match these scores belong to."
        options=${fits.map((m) => ({ value: String(m.id), label: `Round ${m.round}, ${m.machine}: ${names(m)}` }))} />
        <${Button} size="sm" onClick=${() => go("use_other", o.id, Number(wanted))}>Use it<//>` : null}
      <${Button} size="sm" kind="ghost" onClick=${() => go("drop_other", o.id)}>Remove<//></div></div>`;
}

function Matches({ g }) {
  const rounds = g.all_rounds || [], [at, setAt] = useState(0);          // 0: the round being played
  const shown = at && at <= rounds.length ? rounds[at - 1] : g.matches || [];
  const others = g.others || [], number = at && at <= rounds.length ? at : g.round;
  return html`<${Card} cls="net-opt" title=${`Round ${number} of ${g.rounds}`} extra=${rounds.length > 1 ? html`
      <${Select} sm value=${String(at)} onChange=${(v) => setAt(Number(v))} title="Shows another round."
        options=${[{ value: "0", label: g.state === "done" ? "Last round" : "This round" },
          ...rounds.map((_, i) => ({ value: String(i + 1), label: `Round ${i + 1}` }))]} />` : null}>
    <${MoveList} class="lg-matches">${shown.map((m) => html`<${Match} key=${m.id} m=${m} g=${g} />`)}<//>
    ${!at && (g.sits || []).length ? html`<span class="small muted">Sitting out: ${g.sits.join(", ")}</span>` : null}
    ${others.length ? html`<div class="lbl">Games that were set aside</div>
      ${others.map((o) => html`<${Other} key=${o.id} o=${o} g=${g} />`)}` : null}
  <//>`;
}

// ---------------------------------------------------------------- the bracket: a column for each round, the final last
const LAST = ["Final", "Semi-finals", "Quarter-finals"];

function Bracket({ rounds }) {
  const tree = useRef(null), was = useRef(null);
  useLayoutEffect(() => {                                    // a winner's name travels along its line (PAD-2614)
    const on = moves(was.current, rounds);
    was.current = rounds;
    const spot = (r, i) => tree.current.querySelectorAll(".lg-level")[r].querySelectorAll(".lg-tie")[i];
    travel(tree.current, on, (r, i) => ({ tie: spot(r, i), names: [...spot(r, i).querySelectorAll(".ellip")] }), { still: still() });
  }, [rounds]);
  return html`<div class="lg-bracket"><div class="lg-tree" ref=${tree}>${rounds.map((ties, r) => html`<div key=${r} class="lg-level">
    <div class="lbl">${LAST[rounds.length - 1 - r] || `Round ${r + 1}`}</div>
    ${ties.map((tie, i) => html`<div key=${i} class="lg-spot"><div class=${cx("lg-tie", tie.state, tie.bye && "bye")}>
      ${tie.players.map((p, j) => html`<div key=${j} class=${cx(p.won && "won", p.lost && "lost")}>
        <span class="grow ellip">${p.name || (tie.bye ? "Bye" : " ")}</span>
        ${p.score ? html`<span class="lg-score small">${digits(p.score)}</span>` : null}</div>`)}
    </div></div>`)}</div>`)}</div></div>`;
}

const COLUMNS = { golf: ["Balls", "Targets", "Machines"] };

function Standings({ g }) {
  const [points, wins, games] = COLUMNS[g.format] || ["Points", "Wins", "Games"];
  const over = g.state === "done", winners = g.winners || [], late = useRef(over);
  if (!over) late.current = false;               // the winner's line comes in only when the night ends while the page is open
  return html`<${Card} cls="net-opt" title=${g.format === "knockout" ? "Bracket" : over ? "Final standings" : "Standings"}>
    ${over && winners.length ? html`<div class=${cx("lg-winner", !late.current && "came")}><${Icon} name="trophy" />
      <b>${winners.length === 1 ? `Winner: ${winners[0]}` : `Winners: ${winners.join(", ")}`}</b></div>` : null}
    ${g.format === "knockout" ? html`<${Bracket} rounds=${g.bracket || []} />` : html`
    <table class="net-fields lg-table"><thead><tr><th></th><th>Player</th><th>${points}</th><th>${wins}</th><th>${games}</th></tr></thead>
      <${MoveList} as="tbody">${(g.standings || []).map((r) => html`<tr key=${r.id} class=${cx(r.out && "lg-out")}><td>${r.played ? r.place : ""}</td>
        <td>${r.name}</td><td><b>${r.points}</b></td><td>${r.wins}</td><td>${r.played}</td></tr>`)}<//></table>`}
    ${g.format === "groups" ? html`<div class="row"><span class="lbl">Rounds</span>
      <${Select} sm width=${80} value=${String(g.rounds_wanted)} onChange=${(v) => go("set_rounds", Number(v))}
        title="More rounds than were played go on with the night."
        options=${Array.from({ length: 21 - g.all_rounds.length }, (_, i) => String(i + g.all_rounds.length))} /></div>` : null}
    <div class="row">${over ? null : html`<${Button} onClick=${() => go("finish")}>End the night<//>`}
      <${Button} kind=${over ? "primary" : ""} onClick=${() => go("new")} title="Keeps the players and machines, and starts with no scores."
        >New night<//></div>
  <//>`;
}

// ---------------------------------------------------------------- on and off, and the page for a TV
function ShowIt({ g, p }) {
  return html`<${Card} cls="net-opt" title="League night">
    <${Check} checked=${!!g.on} wrap label="Turn on League night" onChange=${(v) => go("turn", v)}
      title="Listens for the machines' scores and shows the standings page on your home network. Off by default." />
    ${g.on && g.code ? html`<div class="net-phone"><${ScanCode} code=${g.code} />
      <div class="net-phone-side"><b>Scan the code, or type the address on a TV</b>
        <span class="mono lg-link">${g.link}</span>
        <div class="row"><${Button} onClick=${() => go("open")}>Open it here<//>
          <${Button} onClick=${() => go("copy")}>Copy the link<//></div>
        <span class=${cx("small", !g.screens && "muted")} role="status">${!g.screens ? "No other screen has the page open"
          : g.screens === 1 ? "1 other screen has the page open" : `${g.screens} other screens have the page open`}</span></div></div>
      <span class="small muted">Anyone on your network can see the standings. Nobody can change anything from there.</span>` : null}
    ${g.on ? html`<${Said} text=${g.why} kind="err" /><${LetIn} p=${p} />` : null}
    <div class="net-field"><span class="lbl">Name of the night</span>
      <${Field} value=${g.name} maxLength="40" onCommit=${(v) => v !== g.name && go("set_name", v)} /></div>
  <//>`;
}

export function LeaguePage({ n, s }) {
  const g = n.league || {}, p = n.phone || {};
  if (!g.state) return null;
  const setup = g.state === "setup";
  return html`<div class="net-stack">
      ${setup ? null : html`<${Matches} g=${g} />`}
      ${setup || g.state === "on" ? html`<${Players} g=${g} /><${Machines} g=${g} n=${n} s=${s} p=${p} />` : null}
    </div>
    <div class="net-stack">
      ${!setup && !g.on ? html`<${Note} kind="warn">League night is off, so no scores come in.<//>` : null}
      ${setup ? html`<${Setup} g=${g} />` : html`<${Standings} g=${g} />`}
      <${ShowIt} g=${g} p=${p} />
    </div>`;
}
