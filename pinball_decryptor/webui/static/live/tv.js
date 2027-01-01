// PAD-2608: the scoreboard for a TV: the games being played, today's best and the champions.
import { $, t, say, node, digits, countScore, nameOf, follow, LANG } from "./live.js";
import { places, glide } from "./listmove.js";
import { attractShow, quiet, showPages } from "./attractshow.js";
import { AFTER, arrives, champion, crowning, goesOn, leaves, onScreen, ranked, watcher } from "./moments.js";
import { finished, raceBoard } from "./duelrace.js";
import { cupUrl, earned, trophyNews } from "./trophymoment.js";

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

// ---------------------------------------------------------------- PAD-2725: two machines in a duel have one race and no cards
const races = new Map();                  // a duel's id -> {el, title, board, seen}

function drawRaces(duels, cards) {
  for (const [id, r] of races) if (!duels.some((d) => d.id === id)) { r.board.end(); r.el.remove(); races.delete(id); }
  const box = $("races"), wide = WIDE.matches;
  box.hidden = !duels.length;
  const els = duels.map((d) => {
    let r = races.get(d.id);
    if (!r) {
      const el = node("div", "duel"), title = node("b"), dots = node("div");
      el.append(title, dots);
      races.set(d.id, r = { el, title, dots, seen: null, board: raceBoard(dots, { t, digits, still: () => STILL.matches }) });
    }
    return r.el;
  });
  if (els.some((el, i) => box.children[i] !== el)) box.append(...els);
  // the machines that play something else keep half of the screen
  const high = innerHeight * (wide ? (cards ? 0.45 : 0.8) : 0.6) / (wide ? duels.length : 1);
  for (const d of duels) {
    const r = races.get(d.id), was = r.seen;
    r.seen = d;
    say(r.title, d.game);
    r.board.update(d, { width: box.clientWidth, height: Math.max(60, high - r.title.offsetHeight) });
    if (finished(was, d) && !STILL.matches) {
      inTurn(async () => {
        await new Promise((done) => setTimeout(done, AFTER));            // the last points are read first
        await r.board.finish(d.game, false);
      });
    }
  }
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

// one moment at a time has the page
let turn = Promise.resolve(), moments = 0;                               // how many there are, the waiting ones too
const inTurn = (go) => {
  moments++;
  return (turn = turn.then(go, go).finally(() => { moments--; }));
};

// a title keeps its old champion until the new one's moment is over
const crowns = crowning({
  play: (c) => inTurn(() => champion({ head: t("New champion"), game: c.game, who: c.who || t("Player {}", c.player), score: digits(c.score) },
    () => settle(c))),
});

// ---------------------------------------------------------------- PAD-2718: the trophies earned last. A new one is listed once its moment is over
const TROPHIES = 3, newTrophies = trophyNews(), coming = new Set(), cups = new Map();

function drawTrophies(list) {
  $("trophies").hidden = !list.length;
  order($("trophies-list"), keyed(cups, list.map((x) => ({ key: x.id })), () => {
    const el = node("article"), picture = node("img"), title = node("b"), who = node("span", "who");
    picture.alt = "";
    el.append(picture, title, who);
    return { el, picture, title, who };
  }).map((x, n) => {
    const src = list[n].picture || cupUrl();
    if (x.picture.getAttribute("src") !== src) x.picture.src = src;
    say(x.title, list[n].title);
    say(x.who, list[n].who);
    return x.el;
  }));
}

const listed = (trophies) => trophies.filter((x) => !coming.has(x.id)).slice(0, TROPHIES);

function takeTrophies(trophies) {
  const fresh = newTrophies(trophies, performance.now());
  if (STILL.matches) { coming.clear(); return; }
  for (const x of fresh) {
    coming.add(x.id);
    // after the champion of the same game, whose moment waits for its score to land
    setTimeout(() => inTurn(() => earned({ head: t("New trophy"), title: x.title, who: x.who, picture: x.picture }, () => hang(x.id))), AFTER + 500);
  }
}

// The new trophy takes its place in the list, its picture unseen: the one in dots flies there.
function hang(id) {
  coming.delete(id);
  draw(last);
  const picture = cups.get(id)?.picture;
  if (!picture || !picture.isConnected || !picture.getBoundingClientRect().width) return null;
  picture.style.visibility = "hidden";
  return { rect: picture.getBoundingClientRect(), show: () => { picture.style.visibility = ""; } };
}

function drawLists(today, champions, trophies) {
  const shown = champions.map((c) => (crowns.has(c.key) ? held.get(c.key) : c)).filter(Boolean), now = JSON.stringify([today, shown, trophies]);
  if (now === told) return;
  told = now;
  drawToday(today);
  drawChampions(shown);
  drawTrophies(trophies);
}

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
  const shape = JSON.stringify([innerWidth, innerHeight, $("side").hidden, $("races").offsetHeight, list.map((m) => [
    m.id, m.game, m.playing, m.names, m.modes.length > 0, (m.playing ? m.scores : m.last).map((s) => s.length)])]);
  const side = JSON.stringify([innerWidth, innerHeight, told, !list.length && !races.size]), was = fittedSide;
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
  if (!list.length) { games.style.fontSize = innerHeight * 0.03 + "px"; return; }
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

// The lists in one size. When even the smallest letters a room can read are too big, the games played longest ago go,
// from the longer list first.
function fitSide() {
  const side = $("side"), least = innerHeight * 0.021;
  if (side.hidden) return;
  const rows = [$("today-list"), $("champions-list")].map((el) => [...el.children]), won = [...$("trophies-list").children];
  for (const el of [...rows.flat(), ...won]) el.hidden = false;
  side.style.fontSize = least + "px";
  while (over(side) && won.length > 1) won.pop().hidden = true;
  while (over(side) && rows[0].length + rows[1].length > 2) {
    const tall = rows.map((els) => (els.length > 1 ? els.reduce((n, el) => n + el.offsetHeight, 0) : 0));
    rows[tall[0] > tall[1] ? 0 : 1].pop().hidden = true;
  }
  biggest(side, least * 0.5, innerHeight * 0.034);
}

// ---------------------------------------------------------------- PAD-2760: a minute without a game, and the page runs a show
const rest = quiet(), show = attractShow({ still: () => STILL.matches });
const SHOW = { start: t("Press Start"), champion: t("Grand champion"), today: t("Today's best"), trophy: t("Latest trophies"), player: (n) => t("Player {}", n), digits };
let last = null, away = false;

// Gives the ms until the page is seen whole again.
function attract() {
  if (!last || away) return show.stop(false);
  const pages = rest.look(last, performance.now()) ? showPages(last, SHOW) : [];
  if (!pages.length) return show.stop(true);
  if (show.on) show.update(pages); else if (!moments && !document.hidden) show.start(pages);
  return 0;
}
setInterval(attract, 1000);
// somebody reads the page
for (const what of ["keydown", "pointerdown", "wheel", "touchstart"]) addEventListener(what, () => { rest.touch(performance.now()); show.stop(true); }, { passive: true });

function draw(state) {
  const fresh = state === last ? { landed: [], crowned: [] } : news(state, performance.now()), was = last;
  last = state;
  away = false;
  const hidden = attract();                                              // a game's start ends the show before anything moves
  if (state !== was) takeTrophies(state.trophies);
  say($("note"), "");
  $("main").classList.remove("away");
  slides = [];
  let landed = [];
  if (STILL.matches) {
    crowns.drop();
  } else {
    const rows = state.today.flatMap((g) => g.top.map((p) => ({ ...p, key: g.key })));
    landed = rows.filter((p) => fresh.landed.includes(p.id)).map((p) => [p, cardScore(p)]);
    for (const c of fresh.crowned) if (!crowns.has(c.key)) held.set(c.key, was.champions.find((x) => x.key === c.key));
    crowns.take(fresh.crowned, state.champions);
    if (landed.length) {
      for (const box of [$("side"), $("today-list"), $("champions-list")]) sliding(box);
      for (const [key, x] of games) {
        sliding(x.rows);
        const top = state.today.find((g) => g.key === key)?.top;
        if (top) for (const [id, row] of x.lines) if (!top.some((p) => p.id === id)) leaves(row);
      }
    }
  }
  const racing = new Set(state.duels.flatMap((d) => d.machines)), list = drawCards(state.machines.filter((m) => !racing.has(m.id)));
  if (state.duels.some((d) => d.state === "on")) say($("games-title"), t("Playing now"));
  const trophies = listed(state.trophies), any = state.today.length + state.champions.length + trophies.length;
  drawLists(state.today, state.champions, trophies);
  const some = list.length + state.duels.length;
  $("games").hidden = !some;
  $("side").hidden = !any;
  $("main").hidden = !some && !any;
  $("main").className = some && any ? "" : "alone";
  say($("empty"), $("main").hidden ? t("No scores yet. They show here once a machine sends its first game to this computer.") : "");
  drawRaces(state.duels, list.length);
  if (!$("main").hidden) fit(list);
  landed.forEach(([p, from], n) => arrives(games.get(p.key)?.lines.get(p.id), digits(p.score), from || cardScore(p), hidden + n * 160));        // measured before anything glides
  for (const [box, from] of slides) glide(from, box, SLIDE);
}

function lost(seconds) {
  if (seconds < 5) return;
  away = true;
  show.stop(false);
  say($("empty"), "");
  say($("note"), t("Can't reach the app. The page comes back when the app is open and this screen is on the same network."));
  $("main").classList.add("away");
}

say($("today-title"), t("Today's best"));
say($("champions-title"), t("Champions"));
say($("trophies-title"), t("Latest trophies"));
document.title = t("Live scores");
addEventListener("resize", () => { if (last) draw(last); show.resize(); });
// a TV that shows the page all evening must not go to sleep
async function stayOn() {
  try { if (!document.hidden) await navigator.wakeLock.request("screen"); } catch { /* not on this browser */ }
}
document.addEventListener("visibilitychange", stayOn);
stayOn();
follow(draw, lost);
