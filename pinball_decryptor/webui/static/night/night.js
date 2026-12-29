// PAD-2340: League night on a TV or a phone. Served on its own (core/phone_page.py), with the app's row mover.
// Everything it says is in NIGHT_TEXT there, which also sends the words in the app's language.
import { places, glide } from "./listmove.js";
import { moves, travel } from "./bracketmove.js";
import { counter } from "./countup.js";
import { follow, playMoment } from "./moment.js";

const $ = (id) => document.getElementById(id);
const WORDS = JSON.parse($("words").textContent);
const LANG = document.documentElement.lang;
const STILL = matchMedia("(prefers-reduced-motion: reduce)");
const t = (text, ...values) => {
  let i = 0;
  return (WORDS[text] || text).replace(/\{\}/g, () => String(values[i++]));
};
const digits = (text) => BigInt(text).toLocaleString(LANG);

function say(id, text) {
  const el = $(id);
  if (el.textContent !== (text || "")) el.textContent = text || "";
  el.hidden = !text;
}

function node(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

// ---------------------------------------------------------------- numbers count up to a new value, but not on the first draw
const COUNT = 1200;
const countScore = counter({ ms: COUNT, format: (n) => n.toLocaleString(LANG) });
const countPoints = counter({ ms: COUNT, format: String });
let opened = false;

// ---------------------------------------------------------------- the standings: a row keeps its element, so it can move
const rows = new Map();

function setCell(cell, text) {
  if (cell.textContent !== text) cell.textContent = text;
}

function glow(el) {
  el.classList.remove("moved");
  void el.offsetWidth;                    // so the same animation starts again
  el.classList.add("moved");
  // a row that changes place is put in again, and that plays a glow left on it once more
  el.addEventListener("animationend", () => el.classList.remove("moved"), { once: true });
}

function setPoints(cell, id, text) {
  const had = cell.dataset.points;
  cell.dataset.points = text;
  countPoints(id, cell, BigInt(Math.floor(Number(text))), text, !opened);       // "10.5": whole points on the way there
  if (had === undefined || had === text || STILL.matches) return;
  glow(cell);
}

function drawStandings(list) {
  const body = $("rows"), was = places(body);
  const here = new Set(list.map((p) => p.id));
  for (const [id, row] of rows) {
    if (!here.has(id)) { row.remove(); rows.delete(id); }
  }
  countPoints.keep(here);
  for (const p of list) {
    let row = rows.get(p.id);
    if (!row) {
      row = node("tr");
      row.append(node("td", "place"), node("td", "name"), node("td", "points"), node("td"), node("td"));
      rows.set(p.id, row);
    }
    const [place, name, points, wins, played] = row.children;
    const class_ = [p.place === 1 && p.played ? "first" : "", p.out ? "out" : ""].join(" ").trim();
    if (row.className !== class_) row.className = class_;
    setCell(place, p.played ? String(p.place) : "");
    setCell(name, p.name);
    setPoints(points, p.id, p.points);
    setCell(wins, String(p.wins));
    setCell(played, String(p.played));
  }
  const order = list.map((p) => rows.get(p.id));
  if (order.every((row, i) => body.children[i] === row)) return;
  body.append(...order);
  // slower than in the app: it is read from across a room
  if (!STILL.matches) glide(was, body, { ms: 700, easing: "cubic-bezier(.2,.8,.2,1)" });
}

// ---------------------------------------------------------------- the bracket: a winner's name travels along its line, and glows as it arrives
const LAST = ["Final", "Semi-finals", "Quarter-finals"];
let shape = "", spots = [], shown = null;

function buildBracket(rounds) {
  spots = rounds.map((ties) => ties.map(() => {
    const tie = node("div");
    const lines = [0, 1].map(() => {
      const line = node("div"), name = node("span", "who"), score = node("span", "score");
      line.append(name, score);
      tie.append(line);
      return { line, name, score };
    });
    return { tie, lines };
  }));
  $("bracket").replaceChildren(...spots.map((ties, r) => {
    const level = node("div", "level"), left = rounds.length - 1 - r;
    level.append(node("h3", "", LAST[left] ? t(LAST[left]) : t("Round {}", r + 1)));
    for (const { tie } of ties) {
      const spot = node("div", "spot");
      spot.append(tie);
      level.append(spot);
    }
    return level;
  }));
}

function drawBracket(rounds, known) {
  const now = rounds.map((ties) => ties.length).join(), fresh = now !== shape;
  if (fresh) buildBracket(rounds);
  shape = now;
  const on = moves(fresh ? null : shown, rounds), lands = new Set(on.map((m) => spots[m.r + 1][m.i >> 1].lines[m.i & 1].name));
  shown = rounds;
  rounds.forEach((ties, r) => ties.forEach((tie, i) => {
    const { tie: box, lines } = spots[r][i], final = r === rounds.length - 1;
    box.className = ["tie", tie.state, tie.bye ? "bye" : ""].join(" ").trim();
    tie.players.forEach((p, j) => {
      const { line, name, score } = lines[j], text = p.name || (tie.bye ? t("Bye") : "");
      const told = !final || known;                  // the night's winner is not given away before the moment
      line.className = told && p.won ? "won" : told && p.lost ? "lost" : "";
      if (name.textContent !== text) {
        name.textContent = text;
        if (r && text && !fresh && !lands.has(name)) glow(name);
      }
      setCell(score, p.score ? digits(p.score) : "");
    });
  }));
  travel($("bracket"), on, (r, i) => ({ tie: spots[r][i].tie, names: spots[r][i].lines.map((l) => l.name) }),
    { still: STILL.matches, landed: glow });
}

// ---------------------------------------------------------------- the matches
const SAYS = { playing: "Playing now", up: "Up now", waiting: "Waiting for players", done: "Done" };
const balls = (p) => (p.missed ? t("Missed") : p.balls === 1 ? t("1 ball") : p.balls ? t("{} balls", p.balls) : "");
let drawn = "", before = new Map();

function drawMatches(list) {
  const now = JSON.stringify(list);
  if (now === drawn) return;
  drawn = now;
  const after = new Map(), numbers = [];
  $("cards").replaceChildren(...list.map((m) => {
    const card = node("div", "match " + m.state), head = node("div", "machine");
    head.append(node("b", "", m.machine),
      node("span", "", m.state === "playing" && m.ball ? t("Ball {}", m.ball) : t(SAYS[m.state])));
    card.append(head);
    if (m.target) card.append(node("div", "target", t("Target {}", digits(m.target))));
    for (const [i, p] of m.players.entries()) {     // numbered: the scores are told apart by who starts first
      const row = node("div", "player" + (p.up ? " now" : "") + (p.won ? " won" : ""));
      const key = m.id + ":" + p.id, moved = before.has(key) && before.get(key) !== p.score;
      after.set(key, p.score);
      const score = node("span", moved ? "score moved" : "score");
      numbers.push([key, score, p.score ? BigInt(p.score) : null, p.score ? digits(p.score) : "–"]);
      row.append(node("span", "nth", String(i + 1)), node("span", "who", p.name), score,
        node("span", "got", m.target ? balls(p) : p.points ? "+" + p.points : ""));
      card.append(row);
    }
    return card;
  }));
  countScore.keep(after);
  for (const [key, el, value, text] of numbers) countScore(key, el, value, text, !opened);
  before = after;
}

// ---------------------------------------------------------------- every two seconds
function draw(night) {
  const over = night.state === "done", on = night.state === "on";
  $("title").textContent = document.title = night.name;
  say("round", night.round && !over ? t("Round {} of {}", night.round, night.rounds) : "");
  say("winner", !over || !night.winners.length ? ""
    : t(night.winners.length === 1 ? "Winner: {}" : "Winners: {}", night.winners.join(", ")));
  say("note", !on && !over ? t("The night has not started yet.") : "");
  const cup = night.format === "knockout" && night.bracket.length > 0, golf = night.format === "golf";
  // the bracket has every result, so the cards are for what is still to play
  const left = cup ? night.matches.filter((m) => m.state !== "done") : [], matches = left.length ? left : night.matches;
  $("standings-title").textContent = t(cup ? "Bracket" : over ? "Final standings" : "Standings");
  $("matches-title").textContent = t(cup ? "Matches" : over ? "Last round" : "This round");
  $("h-points").textContent = t(golf ? "Balls" : "Points");
  $("h-wins").textContent = t(golf ? "Targets" : "Wins");
  $("h-games").textContent = t(golf ? "Machines" : "Games");
  $("bracket").hidden = !cup;
  $("table").hidden = cup;
  $("standings").hidden = !night.standings.length;
  $("matches").hidden = !matches.length;
  const wide = cup ? (matches.length > 6 ? 2 : 1) : matches.length > 8 ? 3 : matches.length > 3 ? 2 : 1;
  const lines = matches.reduce((n, m) => n + m.players.length + (golf ? 3 : 2), 0);
  const root = document.documentElement.style;
  root.setProperty("--people", Math.max(night.standings.length + 1, 6));
  root.setProperty("--wide", wide);
  root.setProperty("--lines", Math.max(Math.ceil(lines / wide) + 2, 12));
  $("main").hidden = false;                // before the rows are measured
  $("main").className = (matches.length ? "" : "alone") + (cup ? " cup" : "") + (golf ? " golf" : "");
  if (cup) {
    root.setProperty("--ties", night.bracket[0].length);
    root.setProperty("--levels", night.bracket.length);
    drawBracket(night.bracket, night.winners.length > 0);
  } else drawStandings(night.standings);
  drawMatches(matches);
  say("sits", night.sits.length ? t("Sitting out: {}", night.sits.join(", ")) : "");
  opened = true;
}

// A round's last score draws the next round too. The finished one stays up first, with its scores counting up, until its
// winner's moment is over; the night's winner is not given away before the moment either.
const show = follow({
  settle: COUNT + 600,
  draw,
  ending: (night, list) => {
    const round = list.reduce((last, n) => Math.max(last, n.round), 0);
    draw(!round ? { ...night, winners: [] }
      : { ...night, state: "on", round, matches: night.last, winners: [], sits: [] });
  },
  play: (list) => playMoment(list, { t }),
});

async function tick() {
  for (let missed = 0; ;) {
    if (!document.hidden) {
      const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 8000);
      let night = null;
      try {
        const res = await fetch("/night/state", { cache: "no-store", signal: stop.signal });
        if (res.ok) night = await res.json();
      } catch { /* said below */ }
      clearTimeout(timer);
      missed = night ? 0 : missed + 1;
      if (night) show(night);
      if (missed >= 2) {
        say("note", t("Can't reach the app. The page comes back when the app is open and this screen is on the same network."));
        $("main").classList.add("away");
      }
    }
    await new Promise((done) => setTimeout(done, 2000));
  }
}

$("h-player").textContent = t("Player");
// a TV that shows the page all evening must not go to sleep
async function stayOn() {
  try { if (!document.hidden) await navigator.wakeLock.request("screen"); } catch { /* not on this browser */ }
}
document.addEventListener("visibilitychange", stayOn);
stayOn();
tick();
