// PAD-2608: the scoreboard for a TV: the games being played, today's best and the champions.
import { $, t, say, node, digits, countScore, nameOf, follow, LANG } from "./live.js";
import { places, glide } from "./listmove.js";
import { FLIGHT, champion, crowning, fly, goesOn, ranked, watcher } from "./moments.js";

// PAD-2657: a browser that asks for less motion gets every change at once
const STILL = matchMedia("(prefers-reduced-motion: reduce)");
const SLIDE = { ms: 600, easing: "cubic-bezier(.3, 0, .2, 1)" };
let slides = [];                          // [box, where its rows were]: they glide once the letters have their size
const sliding = (box) => slides.push([box, places(box)]);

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
  const c = cardOf(m.id), scores = m.playing ? m.scores : m.last, order = ranked(scores);
  c.el.className = m.playing ? "playing" : "idle";
  say(c.title, m.game);
  say(c.state, !m.playing ? t("Last game") : m.ball ? t("Ball {}", m.ball) : t("Playing now"));
  // a line belongs to a player and stands where the score is: the leader first
  const had = new Map([...c.lines.children].map((el) => [Number(el.dataset.player), el]));
  for (const [i, el] of had) if (i >= scores.length) { el.remove(); had.delete(i); }
  const before = [...had.keys()], now = order.filter((i) => had.has(i));
  const same = before.every((i, n) => i === now[n]), slides = !same && goesOn(c.drawn, scores) && !STILL.matches;
  c.drawn = { playing: m.playing, scores };
  if (slides) {
    sliding(c.lines);
    for (const i of now) rise(had.get(i), now.indexOf(i) < before.indexOf(i));
  }
  scores.forEach((score, i) => {
    let line = had.get(i);
    const fresh = !line;
    if (fresh) {
      line = node("div", "line");
      line.dataset.player = i;
      line.append(node("span", "who"), node("span", "score"));
      had.set(i, line);
    }
    line.classList.toggle("up", m.playing && m.player === i + 1);
    say(line.firstChild, nameOf(m.names, i));
    countScore(`${m.id} ${i}`, line.lastChild, BigInt(score), digits(score), fresh);
  });
  if (order.some((i, n) => c.lines.children[n] !== had.get(i))) c.lines.append(...order.map((i) => had.get(i)));
  say(c.modes, m.modes.join("  ·  "));
  return c.el;
}

// the one who takes the lead passes in front
function rise(line, up) {
  line.classList.toggle("rise", up);
  clearTimeout(line.rising);
  if (up) line.rising = setTimeout(() => line.classList.remove("rise"), SLIDE.ms);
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
const news = watcher(), held = new Map(), games = new Map(), kings = new Map();      // a title's key -> what the page has of it

const dayText = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(LANG, { day: "numeric", month: "short", year: "numeric" });

// box gets these children in this order; the ones that are there already stay, so they can move
function order(box, els) {
  for (const el of [...box.children]) if (!els.includes(el)) el.remove();
  if (els.some((el, i) => box.children[i] !== el)) box.append(...els);
}

function keyed(map, items, make) {
  const here = new Set(items.map((x) => x.key));
  for (const key of map.keys()) if (!here.has(key)) map.delete(key);
  return items.map((x) => {
    if (!map.has(x.key)) map.set(x.key, make());
    return map.get(x.key);
  });
}

function drawToday(today) {
  $("today").hidden = !today.length;
  order($("today-list"), keyed(games, today, () => {
    const el = node("article"), title = node("b"), rows = node("div", "rows");
    el.append(title, rows);
    return { el, title, rows, lines: new Map() };
  }).map((x, n) => {
    const g = today[n];
    say(x.title, g.game);
    order(x.rows, keyed(x.lines, g.top.map((p) => ({ key: p.id })), () => {
      const line = node("div", "line");
      line.append(node("span", "place"), node("span", "who"), node("span", "score"));
      return line;
    }).map((line, i) => {
      const [place, who, score] = line.children;
      line.classList.toggle("first", i === 0);
      say(place, String(i + 1));
      say(who, g.top[i].who || "–");
      say(score, digits(g.top[i].score));
      return line;
    }));
    return x.el;
  }));
}

function drawChampions(champions) {
  $("champions").hidden = !champions.length;
  order($("champions-list"), keyed(kings, champions, () => {
    const el = node("article"), title = node("b"), day = node("span", "day"), line = node("div", "line first");
    line.append(node("span", "who"), node("span", "score"));
    el.append(title, day, line);
    return { el, title, day, line };
  }).map((x, n) => {
    const c = champions[n];
    say(x.title, c.game);
    say(x.day, dayText(c.day));
    say(x.line.firstChild, c.who || "–");
    say(x.line.lastChild, digits(c.score));
    return x.el;
  }));
}

// a title keeps its old champion until the new one's moment is over
const crowns = crowning({
  play: (c) => champion({ head: t("New champion"), game: c.game, who: c.who || t("Player {}", c.player), score: digits(c.score) },
    () => settle(c)),
});

function drawLists(today, champions) {
  const shown = champions.map((c) => (crowns.has(c.key) ? held.get(c.key) : c)).filter(Boolean), now = JSON.stringify([today, shown]);
  if (now === told) return;
  told = now;
  drawToday(today);
  drawChampions(shown);
}

const onScreen = (r) => r.width > 0 && r.top >= 0 && r.bottom <= innerHeight + 1;

// The new champion takes its place in the list, unseen: the dots go there.
function settle(c) {
  held.set(c.key, last.champions.find((x) => x.id === c.id) || c);
  crowns.done(c);
  draw(last);
  const line = kings.get(c.key)?.line, rects = line && [...line.children].map((el) => el.getBoundingClientRect());
  if (!rects || !rects.every(onScreen)) return null;
  line.style.visibility = "hidden";
  return { who: rects[0], score: rects[1], show: () => { line.style.visibility = ""; } };
}

// ---------------------------------------------------------------- a score goes from its game's card to Today's best
// (the card's own number may still be counting up to it: a machine that only sends finished games, or a bonus at the end)
function cardScore(p) {
  const c = cards.get(p.from), line = c && [...c.lines.children].find((el) => Number(el.dataset.player) === p.player - 1);
  return line && c.drawn.scores[p.player - 1] === p.score ? line.lastChild.getBoundingClientRect() : null;
}

function leaves(row) {                    // the one that is out of the best three
  const r = row.getBoundingClientRect(), el = row.cloneNode(true);
  if (!onScreen(r)) return;
  const over = node("div", "gone");
  over.style.cssText = `left:${r.left}px;top:${r.top}px;width:${r.width}px;font-size:${getComputedStyle(row).fontSize}`;
  over.append(el);
  document.body.append(over);
  over.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: `translateY(${r.height}px)` }], { duration: 450, fill: "forwards", easing: "ease-in" });
  setTimeout(() => over.remove(), 460);
}

function land(p, from, n) {
  const row = games.get(p.key)?.lines.get(p.id), to = row && row.lastChild.getBoundingClientRect();
  if (!to || !from || !onScreen(to) || !onScreen(from)) return;
  row.style.visibility = "hidden";
  const text = digits(p.score), delay = n * 160;
  fly(text, from, to, delay);
  setTimeout(() => {
    row.style.visibility = "";
    row.classList.add("glow");
    setTimeout(() => row.classList.remove("glow"), 1300);
  }, delay + FLIGHT - 20);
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

// Looking for the size lays the page out many times, which a TV feels: each half is done again only when it changed.
let fitted = "", fittedSide = "";

function fit(list) {
  const shape = JSON.stringify([innerWidth, innerHeight, $("side").hidden, list.map((m) => [
    m.id, m.game, m.playing, m.names, m.modes.length > 0, (m.playing ? m.scores : m.last).map((s) => s.length)])]);
  const side = JSON.stringify([innerWidth, innerHeight, told, !list.length]), was = fittedSide;
  fittedSide = side;
  if (shape !== fitted) {
    fitted = shape;
    fitGames(list);
  }
  if (side !== was && WIDE.matches) fitSide();
}

function fitGames(list) {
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
      games.style.fontSize = top[0] + 0.5 + "px";
      if (cols > 1 && (over(games) || (whole && cut(games)))) continue;                  // no better than what there is
      const px = biggest(games, 8, most, whole);
      if (px > top[0]) top = [px, cols];
    }
  }
  box.style.gridTemplateColumns = `repeat(${top[1]}, minmax(0, 1fr))`;
  games.style.fontSize = top[0] + "px";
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
  const fresh = state === last ? { landed: [], crowned: [] } : news(state, performance.now()), was = last;
  last = state;
  say($("note"), "");
  $("main").classList.remove("away");
  slides = [];
  let coming = [];
  if (STILL.matches) {
    crowns.drop();
  } else {
    const rows = state.today.flatMap((g) => g.top.map((p) => ({ ...p, key: g.key })));
    coming = rows.filter((p) => fresh.landed.includes(p.id)).map((p) => [p, cardScore(p)]);
    for (const c of fresh.crowned) if (!crowns.has(c.key)) held.set(c.key, was.champions.find((x) => x.key === c.key));
    crowns.take(fresh.crowned, state.champions);
    if (coming.length) {
      for (const box of [$("side"), $("today-list"), $("champions-list")]) sliding(box);
      for (const [key, x] of games) {
        sliding(x.rows);
        const top = state.today.find((g) => g.key === key)?.top;
        if (top) for (const [id, row] of x.lines) if (!top.some((p) => p.id === id)) leaves(row);
      }
    }
  }
  const list = drawCards(state.machines), any = state.today.length + state.champions.length;
  drawLists(state.today, state.champions);
  $("games").hidden = !list.length;
  $("side").hidden = !any;
  $("main").hidden = !list.length && !any;
  $("main").className = list.length && any ? "" : "alone";
  say($("empty"), $("main").hidden ? t("No scores yet. They show here once a machine sends its first game to this computer.") : "");
  if (!$("main").hidden) fit(list);
  coming.forEach(([p, from], n) => land(p, from || cardScore(p), n));        // measured before anything glides
  for (const [box, from] of slides) glide(from, box, SLIDE);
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
