// PAD-2340: League night on a TV or a phone. Plain script, served on its own (core/phone_page.py).
// Everything it says is in NIGHT_TEXT there, which also sends the words in the app's language.
"use strict";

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

// ---------------------------------------------------------------- the standings: a row keeps its element, so it can move
const rows = new Map();

function setCell(cell, text, flash) {
  if (cell.textContent === text) return;
  const had = cell.textContent !== "";
  cell.textContent = text;
  if (!flash || !had || STILL.matches) return;
  cell.classList.remove("moved");
  void cell.offsetWidth;                  // so the same animation starts again
  cell.classList.add("moved");
  // a row that changes place is put in again, and that plays a glow left on it once more
  cell.addEventListener("animationend", () => cell.classList.remove("moved"), { once: true });
}

function drawStandings(list) {
  const body = $("rows"), was = new Map();
  for (const [id, row] of rows) was.set(id, row.getBoundingClientRect().top);
  const here = new Set(list.map((p) => p.id));
  for (const [id, row] of rows) {
    if (!here.has(id)) { row.remove(); rows.delete(id); }
  }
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
    setCell(points, p.points, true);
    setCell(wins, String(p.wins));
    setCell(played, String(p.played));
  }
  const order = list.map((p) => rows.get(p.id));
  if (order.every((row, i) => body.children[i] === row)) return;
  body.append(...order);
  if (STILL.matches) return;
  for (const [id, row] of rows) {
    const by = was.has(id) ? was.get(id) - row.getBoundingClientRect().top : 0;
    if (Math.abs(by) > 1) {
      row.animate([{ transform: `translateY(${by}px)` }, { transform: "none" }],
        { duration: 700, easing: "cubic-bezier(.2,.8,.2,1)" });
    }
  }
}

// ---------------------------------------------------------------- the matches
const SAYS = { playing: "Playing now", up: "Up now", waiting: "Waiting for players", done: "Done" };
let drawn = "", before = new Map();

function drawMatches(list) {
  const now = JSON.stringify(list);
  if (now === drawn) return;
  drawn = now;
  const after = new Map();
  $("cards").replaceChildren(...list.map((m) => {
    const card = node("div", "match " + m.state), head = node("div", "machine");
    head.append(node("b", "", m.machine),
      node("span", "", m.state === "playing" && m.ball ? t("Ball {}", m.ball) : t(SAYS[m.state])));
    card.append(head);
    for (const [i, p] of m.players.entries()) {     // numbered: the scores are told apart by who starts first
      const row = node("div", "player" + (p.up ? " now" : "") + (p.won ? " won" : ""));
      const key = m.id + ":" + p.id, moved = before.has(key) && before.get(key) !== p.score;
      after.set(key, p.score);
      row.append(node("span", "nth", String(i + 1)), node("span", "who", p.name),
        node("span", moved ? "score moved" : "score", p.score ? digits(p.score) : "–"),
        node("span", "got", p.points ? "+" + p.points : ""));
      card.append(row);
    }
    return card;
  }));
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
  $("standings-title").textContent = t(over ? "Final standings" : "Standings");
  $("matches-title").textContent = t(over ? "Last round" : "This round");
  $("standings").hidden = !night.standings.length;
  $("matches").hidden = !night.matches.length;
  const wide = night.matches.length > 8 ? 3 : night.matches.length > 3 ? 2 : 1;
  const lines = night.matches.reduce((n, m) => n + m.players.length + 2, 0);
  const root = document.documentElement.style;
  root.setProperty("--people", Math.max(night.standings.length + 1, 6));
  root.setProperty("--wide", wide);
  root.setProperty("--lines", Math.max(Math.ceil(lines / wide) + 2, 12));
  $("main").hidden = false;                // before the rows are measured
  $("main").className = night.matches.length ? "" : "alone";
  drawStandings(night.standings);
  drawMatches(night.matches);
  say("sits", night.sits.length ? t("Sitting out: {}", night.sits.join(", ")) : "");
}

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
      if (night) draw(night);
      if (missed >= 2) {
        say("note", t("Can't reach the app. The page comes back when the app is open and this screen is on the same network."));
        $("main").classList.add("away");
      }
    }
    await new Promise((done) => setTimeout(done, 2000));
  }
}

for (const [id, text] of [["h-player", "Player"], ["h-points", "Points"], ["h-wins", "Wins"], ["h-games", "Games"]]) {
  $(id).textContent = t(text);
}
// a TV that shows the page all evening must not go to sleep
async function stayOn() {
  try { if (!document.hidden) await navigator.wakeLock.request("screen"); } catch { /* not on this browser */ }
}
document.addEventListener("visibilitychange", stayOn);
stayOn();
tick();
