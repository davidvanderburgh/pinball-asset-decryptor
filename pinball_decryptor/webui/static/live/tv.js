// PAD-2608: the scoreboard for a TV: the games being played, today's best and the champions.
import { $, t, say, node, digits, countScore, nameOf, follow, LANG } from "./live.js";

// ---------------------------------------------------------------- the machines: a card and its lines stay, so a score can count up
const cards = new Map();

function cardOf(id) {
  let c = cards.get(id);
  if (!c) {
    const el = node("article"), head = node("header"), title = node("b"), state = node("span"), lines = node("div"), modes = node("p", "modes");
    head.append(title, state);
    el.append(head, lines, modes);
    cards.set(id, c = { el, title, state, lines, modes });
  }
  return c;
}

function drawCard(m) {
  const c = cardOf(m.id), scores = m.playing ? m.scores : m.last;
  c.el.className = m.playing ? "playing" : "idle";
  say(c.title, m.game);
  say(c.state, !m.playing ? t("Last game") : m.ball ? t("Ball {}", m.ball) : t("Playing now"));
  while (c.lines.children.length > scores.length) c.lines.lastChild.remove();
  scores.forEach((score, i) => {
    let line = c.lines.children[i];
    const fresh = !line;
    if (fresh) {
      line = node("div", "line");
      line.append(node("span", "who"), node("span", "score"));
      c.lines.append(line);
    }
    line.classList.toggle("up", m.playing && m.player === i + 1);
    say(line.firstChild, nameOf(m.names, i));
    countScore(`${m.id} ${i}`, line.lastChild, BigInt(score), digits(score), fresh);
  });
  say(c.modes, m.modes.join("  ·  "));
  return c.el;
}

function drawCards(machines) {
  // who plays comes first; the others keep their order, so nothing jumps while a game goes on
  const list = [...machines.filter((m) => m.playing), ...machines.filter((m) => !m.playing && m.last.length)];
  const here = new Set(list.map((m) => m.id));
  for (const [id, c] of cards) if (!here.has(id)) { c.el.remove(); cards.delete(id); }
  countScore.keep(new Set(list.flatMap((m) => (m.playing ? m.scores : m.last).map((_, i) => `${m.id} ${i}`))));
  const els = list.map(drawCard), box = $("cards");
  if (els.some((el, i) => box.children[i] !== el)) box.append(...els);
  say($("games-title"), list.some((m) => m.playing) ? t("Playing now") : t("Last game"));
  return list;
}

// ---------------------------------------------------------------- the two lists
let told = "";

const dayText = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(LANG, { day: "numeric", month: "short", year: "numeric" });

function best(place, who, score) {
  const line = node("div", place === 1 ? "line first" : "line");
  line.append(node("span", "place", String(place)), node("span", "who", who || "–"), node("span", "score", digits(score)));
  return line;
}

function drawLists(today, champions) {
  const now = JSON.stringify([today, champions]);
  if (now === told) return;
  told = now;
  $("today").hidden = !today.length;
  $("today-list").replaceChildren(...today.map((g) => {
    const el = node("article");
    el.append(node("b", "", g.game), ...g.top.map((p, i) => best(i + 1, p.who, p.score)));
    return el;
  }));
  $("champions").hidden = !champions.length;
  $("champions-list").replaceChildren(...champions.map((c) => {
    const el = node("article"), line = node("div", "line first");
    line.append(node("span", "who", c.who || "–"), node("span", "score", digits(c.score)));
    el.append(node("b", "", c.game), node("span", "day", dayText(c.day)), line);
    return el;
  }));
}

// ---------------------------------------------------------------- a TV shows all of it: the biggest letters that fit
const WIDE = matchMedia("(min-width: 900px)");
// a score that eats the padding of its row is too wide too, and scrollWidth does not say so
const spills = (row) => {
  const end = row.lastElementChild;
  if (!row.clientWidth) return false;                                    // a hidden one
  return row.scrollWidth > row.clientWidth + 1 || (end && end.getBoundingClientRect().right
    > row.getBoundingClientRect().right - parseFloat(getComputedStyle(row).paddingRight) + 1);
};
const over = (el) => el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1
  || [...el.querySelectorAll(".line, header")].some(spills);

const cut = (el) => [...el.querySelectorAll(".who, header b")].some((x) => x.scrollWidth > x.clientWidth + 1);

function biggest(el, least, most, whole) {
  let low = least, high = most;
  while (high - low > 0.5) {
    const px = (low + high) / 2;
    el.style.fontSize = px + "px";
    if (over(el) || (whole && cut(el))) high = px; else low = px;
  }
  el.style.fontSize = low + "px";
  return low;
}

let fitted = "";

function fit(list) {
  const shape = JSON.stringify([innerWidth, innerHeight, told, list.map((m) => [
    m.id, m.game, m.playing, m.names, m.modes.length > 0, (m.playing ? m.scores : m.last).map((s) => s.length)])]);
  if (shape === fitted) return;
  fitted = shape;
  const games = $("games"), box = $("cards");
  if (!WIDE.matches) {
    for (const el of [games, $("side")]) el.style.fontSize = "";
    for (const el of $("side").querySelectorAll("article")) el.hidden = false;
    box.style.gridTemplateColumns = "";
    return;
  }
  const most = innerHeight * 0.075;
  let top = [0, 1];
  // the names whole, unless that makes letters too small for a room: then the long ones are cut
  for (const whole of [true, false]) {
    if (top[0] >= innerHeight * 0.026) break;
    top = [0, 1];
    for (let cols = 1; cols <= Math.min(3, list.length); cols++) {
      box.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
      const px = biggest(games, 8, most, whole);
      if (px > top[0]) top = [px, cols];
    }
  }
  box.style.gridTemplateColumns = `repeat(${top[1]}, minmax(0, 1fr))`;
  games.style.fontSize = top[0] + "px";
  fitSide();
}

// Both lists in one size. When even the smallest letters a room can read are too big, the games played longest ago go,
// from the longer list first.
function fitSide() {
  const side = $("side"), least = innerHeight * 0.021;
  if (side.hidden) return;
  const rows = [$("today-list"), $("champions-list")].map((el) => [...el.children]);
  for (const el of rows.flat()) el.hidden = false;
  side.style.fontSize = least + "px";
  while (over(side) && rows[0].length + rows[1].length > 2) {
    const tall = rows.map((els) => (els.length > 1 ? els.reduce((n, el) => n + el.offsetHeight, 0) : 0));
    rows[tall[0] > tall[1] ? 0 : 1].pop().hidden = true;
  }
  biggest(side, least * 0.5, innerHeight * 0.034);
}

let last = null;

function draw(state) {
  last = state;
  say($("note"), "");
  $("main").classList.remove("away");
  const list = drawCards(state.machines), any = state.today.length + state.champions.length;
  drawLists(state.today, state.champions);
  $("games").hidden = !list.length;
  $("side").hidden = !any;
  $("main").hidden = !list.length && !any;
  $("main").className = list.length && any ? "" : "alone";
  say($("empty"), $("main").hidden ? t("No scores yet. They show here once a machine sends its first game to this computer.") : "");
  if (!$("main").hidden) fit(list);
}

function lost(seconds) {
  if (seconds < 5) return;
  say($("empty"), "");
  say($("note"), t("Can't reach the app. The page comes back when the app is open and this screen is on the same network."));
  $("main").classList.add("away");
}

say($("today-title"), t("Today's best"));
say($("champions-title"), t("Champions"));
document.title = t("Live scores");
addEventListener("resize", () => last && draw(last));
// a TV that shows the page all evening must not go to sleep
async function stayOn() {
  try { if (!document.hidden) await navigator.wakeLock.request("screen"); } catch { /* not on this browser */ }
}
document.addEventListener("visibilitychange", stayOn);
stayOn();
follow(draw, lost);
