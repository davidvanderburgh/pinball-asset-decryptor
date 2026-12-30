// PAD-2718: Trophies (webui/trophies_host.py; the rules are core/trophies.py): the goals, who earned them, and what it takes
// for this computer to hear of it. The moment on the TV and the phone is core/trophymoment.js.
import { html, cx, Card, Check, Field, Select, Button, call, thumbUrl, useState } from "../core/ui.js";
import { cupUrl } from "../core/trophymoment.js";
import { Said, LetIn, ScoresHere } from "./home_page.js";

const go = (what, ...args) => call("network.trophies_do", what, ...args);
const digits = (text) => String(text ?? "").replace(/\D/g, "").slice(0, 15);
const grouped = (text) => (digits(text) ? Number(digits(text)).toLocaleString("en-US") : "");
const dayOf = (at) => new Date(at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

const picture = (t, size) => (t.picture ? thumbUrl(t.picture, size, size) : cupUrl());

// what the page's fields hold, from a trophy or for a new one
const draftOf = (t) => {
  const r = t ? t.rule : { kind: "score" };
  return { id: t ? t.id : "", name: t ? t.name : "", kind: r.kind, points: r.points ? grouped(r.points) : "", mode: r.mode || "",
    won: r.won !== false, of: r.of || "wins", count: r.count ? String(r.count) : "", beat: r.kind === "board" && !r.points,
    game: t ? t.game : "", first: t ? t.first : false };
};
const ruleOf = (d) => {
  const points = Number(digits(d.points)) || 0, count = Number(digits(d.count)) || 0;
  return d.kind === "score" ? { kind: "score", points } : d.kind === "mode" ? { kind: "mode", mode: d.mode, won: d.won }
    : d.kind === "board" ? { kind: "board", mode: d.mode, points: d.beat ? 0 : points }
    : { kind: "streak", of: d.of, count, points };
};

const Row = ({ label, children }) => html`<div class="net-field"><span class="lbl">${label}</span>${children}</div>`;

function Editor({ v, draft, close }) {
  const [d, setD] = useState(draft);
  const [why, setWhy] = useState("");
  const set = (k) => (value) => setD((was) => ({ ...was, [k]: value }));
  const kinds = [{ value: "score", label: "A score in one game" }, { value: "mode", label: "A mode, won or played to its end" },
    { value: "board", label: "The points of one run of a mode" }, { value: "streak", label: "Several games or days in a row" }];
  const save = async () => {
    const rule = ruleOf(d);
    if (rule.kind === "board" && !d.beat && !rule.points) { setWhy("Type how many points it takes."); return; }
    const no = await go("save", d.id, { name: d.name, rule, game: d.game, first: d.first });
    setWhy(no || "");
    if (!no) close();
  };
  const points = html`<${Row} label="Points"><${Field} value=${d.points} placeholder="500,000,000" maxLength=${19} width=${190}
    onChange=${set("points")} onCommit=${(x) => set("points")(grouped(x))} /><//>`;
  const mode = html`<${Row} label="Mode"><${Field} value=${d.mode} placeholder="The mode's name" list="trophy-modes" maxLength=${80}
      title="Pick one from the list, or type the name as the machine shows it." onChange=${set("mode")} />
    <datalist id="trophy-modes">${v.modes.map((m) => html`<option key=${m} value=${m} />`)}</datalist><//>`;
  return html`<${Card} cls="net-opt" title=${d.id ? "Change the trophy" : "New trophy"}
      footer=${html`<${Button} kind="primary" onClick=${save}>Save the trophy<//><${Button} onClick=${close}>Cancel<//><${Said} text=${why} kind="err" />`}>
    <${Row} label="Name"><${Field} value=${d.name} placeholder="Half a billion" maxLength=${40} autoFocus onChange=${set("name")} /><//>
    <${Row} label="What earns it"><${Select} value=${d.kind} options=${kinds} onChange=${set("kind")} label="What earns it" /><//>
    ${d.kind === "score" ? points : d.kind === "mode" ? html`${mode}
        <${Row} label="How"><${Select} value=${d.won ? "won" : "played"} onChange=${(x) => set("won")(x === "won")} label="How"
            options=${[{ value: "won", label: "Win it" }, { value: "played", label: "Play it to its end" }]} />
          <span class="small muted">${d.won ? "A mode is won when its goal is reached before the time runs out. Only modes made with this app tell that. If an older version of the app put them on the machine, write them again."
            : "The player's mode ended, won or not. On Stern Spike 2 and Spike 3 this works for the game's own modes too."}</span><//>`
      : d.kind === "board" ? html`${mode}
        <${Check} checked=${d.beat} wrap label="Beat the best run so far" onChange=${set("beat")}
          title="The best run is the highest that machines have sent to this computer. Two runs are needed before anyone can beat one." />
        ${d.beat ? null : points}
        <p class="small muted">Only modes made with this app tell their points. If an older version of the app put them on the machine, write them again.</p>`
      : html`<div class="tr-streak"><${Row} label="How many in a row"><${Field} value=${d.count} placeholder="3" maxLength=${3} width=${80} onChange=${set("count")} /><//>
          <${Row} label="Of what"><${Select} value=${d.of} onChange=${set("of")} label="Of what" options=${[{ value: "wins", label: "Games won against others" },
            { value: "score", label: "Games with a score" }, { value: "days", label: "Days with a game" }]} /><//></div>
        ${d.of === "score" ? points : null}`}
    <${Row} label="On which game"><${Field} value=${d.game} placeholder="Any game" list="trophy-games" maxLength=${60}
        title="Leave it empty for any game. A Pro, a Premium and an LE count as the same game." onChange=${set("game")} />
      <datalist id="trophy-games">${v.games.map((g) => html`<option key=${g} value=${g} />`)}</datalist><//>
    <${Check} checked=${d.first} wrap label="Only for the first player to do it" onChange=${set("first")}
      title="The first player to do it keeps the trophy, and nobody else can earn it. Off by default: every player can earn it once." />
  <//>`;
}

function Trophy({ t, edit }) {
  const who = t.has.map((a) => a.name);
  return html`<li class="tr-row">
    <img src=${picture(t, 72)} alt="" width="72" height="72" />
    <div class="tr-what"><b class="notr">${t.name}</b><span class="small muted">${t.words}</span>
      <span class=${cx("small", who.length ? "ok-ink" : "muted")}>${!who.length ? "Nobody has it yet" : who.length <= 4 ? `Earned by ${who.join(", ")}`
        : `Earned by ${who.slice(0, 3).join(", ")} and ${who.length - 3} more`}</span>
      ${t.why ? html`<span class="small err-ink" role="alert">${t.why}</span>` : null}
      <div class="row"><${Button} size="sm" onClick=${edit}>Change…<//>
        <${Button} size="sm" drop disabled=${t.busy} onClick=${() => go("picture", t.id)}
          title="Pick a picture for this trophy. You can also drop a file here.">${t.busy ? "Reading…" : "Picture…"}<//>
        ${t.picture ? html`<${Button} size="sm" onClick=${() => go("no_picture", t.id)} title="Uses the app's cup again.">Remove the picture<//>` : null}
        <${Button} size="sm" onClick=${() => go("remove", t.id)}>Remove<//></div></div>
  </li>`;
}

function Winners({ items }) {
  const people = new Map();
  for (const t of items) for (const a of t.has) {
    if (!people.has(a.name)) people.set(a.name, []);
    people.get(a.name).push({ ...a, t });
  }
  if (!people.size) return null;
  const list = [...people].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  return html`<${Card} cls="net-opt" title="Who has what">
    ${list.map(([name, got]) => html`<section key=${name} class="tr-who" aria-label=${name}><b class="notr">${name}</b>
      <ul>${got.sort((a, b) => b.at - a.at).map((a) => html`<li key=${a.id}><img src=${picture(a.t, 32)} alt="" width="32" height="32" />
        <div><span class="notr">${a.t.name}</span><span class="small muted">${[dayOf(a.at), a.game, a.score && `${grouped(a.score)} points`].filter(Boolean).join(" · ")}</span></div>
        <${Button} size="sm" onClick=${() => go("take_back", a.id)} title="Takes this trophy from the player, for when somebody else was playing.">Take back…<//></li>`)}</ul>
    </section>`)}
  <//>`;
}

const open = (key) => call("network.open_sub", key);

export function TrophiesPage({ n, s }) {
  const v = n.trophies || { items: [], modes: [], games: [] }, p = n.phone || {}, live = n.live || {};
  const [draft, setDraft] = useState(null);
  const some = v.items.length > 0, byMode = v.items.some((t) => t.rule.kind === "mode" || t.rule.kind === "board");
  return html`<div class="net-stack">
      ${draft ? html`<${Editor} key=${draft.id || "new"} v=${v} draft=${draft} close=${() => setDraft(null)} />` : null}
      <${Card} cls="net-opt goto-net-trophies" title="Trophies">
        <p class="net-does">Set a goal, name it and give it a picture. Each player who reaches it earns the trophy once.</p>
        ${some ? html`<ul class="tr-list">${v.items.map((t) => html`<${Trophy} key=${t.id} t=${t} edit=${() => setDraft(draftOf(t))} />`)}</ul>`
          : html`<div class="tr-none"><img src=${cupUrl()} alt="" width="96" height="96" /><span class="muted">No trophies yet.</span></div>`}
        ${draft ? null : html`<div class="row"><${Button} kind=${some ? "" : "primary"} icon="plus" onClick=${() => setDraft(draftOf(null))}>New trophy<//></div>`}
      <//>
    </div>
    <div class="net-stack">
      <${Card} cls="net-opt" title="How the app knows">
        <div class="lbl">Scores from the machine</div>
        <${ScoresHere} n=${n} s=${s} p=${p} off="Make a trophy first." missing="This game can't send its scores." />
        ${byMode && s.feed_on && !s.feed_live && !s.feed_serial ? html`<${Said} kind="err" text="A trophy for a mode needs the scores during the game too. Press Send scores here to turn that on." />` : null}
        <span class="small muted">Games the machine recorded by itself count too, once the app has copied them.</span>
        <div class="lbl">Players' names</div>
        <p class="net-does">Only a player with a name can earn a trophy. ${p.on ? "Type the names on the phone page before a game."
          : "Turn on the phone page and type the names there before a game."}</p>
        ${p.on ? null : html`<div class="row"><${Button} onClick=${() => open("phone")}>Open Phone page<//></div>`}
        ${some ? html`<${Said} text=${p.why} kind="err" /><${LetIn} p=${p} />` : null}
      <//>
      <${Card} cls="net-opt" title="Where they show">
        <p class="net-does">${live.on ? "The TV page shows each new trophy over the whole screen, and lists the latest three."
          : "Turn on the TV page, and each new trophy fills the screen for a moment."}</p>
        <p class="net-does">${p.on ? "The phone page lists every player's trophies." : "The phone page lists every player's trophies once it is turned on."}</p>
        ${live.on ? null : html`<div class="row"><${Button} onClick=${() => open("live")}>Open TV and topper<//></div>`}
      <//>
      <${Winners} items=${v.items} />
    </div>`;
}
