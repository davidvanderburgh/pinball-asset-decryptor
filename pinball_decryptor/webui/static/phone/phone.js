// PAD-2292: the phone page. Served on its own (core/phone_page.py), with the app's number counter and the
// moments of a game and of League night.
// Everything it says is in PAGE_TEXT there, which also sends the words in the app's language.
import { counter } from "./countup.js";
import { GAP, broken, gameNews, overPanel, stage, ticker } from "./gamemoments.js";
import { places, glide } from "./listmove.js";
import { follow, playMoment } from "./moment.js";
import { FLIGHT, arrives, champion, crowning, leaves, onScreen, ranked, watcher } from "./moments.js";
import { cupUrl, earned, trophyNews } from "./trophymoment.js";

const $ = (id) => document.getElementById(id);
const WORDS = JSON.parse($("words").textContent);
const LANG = document.documentElement.lang;
const t = (text, value) => (WORDS[text] || text).replace("{}", value === undefined ? "" : value);
const wait = (ms) => new Promise((done) => setTimeout(done, ms));

// The key came in the link's # part, which is never sent. Kept for a page opened again without it.
function readKey() {
  const got = new URLSearchParams(location.hash.slice(1)).get("k");
  try {
    if (got) localStorage.setItem("pad-key", got);
    return got || localStorage.getItem("pad-key") || "";
  } catch {
    return got || "";
  }
}
let key = readKey();

function ask(path, body, ms = 8000) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), ms);
  return fetch(path, {
    method: body ? "POST" : "GET", cache: "no-store", signal: stop.signal,
    headers: body ? { "X-PAD-Key": key, "Content-Type": "application/json" } : { "X-PAD-Key": key },
    body: body ? JSON.stringify(body) : undefined,
  }).finally(() => clearTimeout(timer));
}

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

// ---------------------------------------------------------------- scores
const digits = (text) => BigInt(text).toLocaleString(LANG);
const COUNT = 900;
const countScore = counter({ ms: COUNT, format: (n) => n.toLocaleString(LANG) });
// PAD-2670: a phone set to less motion gets every change at once
const STILL = matchMedia("(prefers-reduced-motion: reduce)");
const SLIDE = { ms: 600, easing: "cubic-bezier(.3, 0, .2, 1)" };
let drawn = "", before = [], played = null;              // played: the game the scores before are of
const rows = new Map();                                  // a player's number, 0 first -> the row, kept so it can move
const nameOf = (names, i) => names[i] || t("Player {}", i + 1);

// box gets these children in this order; the ones that are there already stay, so they can move
function order(box, els) {
  for (const el of [...box.children]) if (!els.includes(el)) el.remove();
  if (els.some((el, i) => box.children[i] !== el)) box.append(...els);
}

function rowOf(i) {
  if (!rows.has(i)) {
    const el = node("div", "player"), who = node("div", "who"), name = node("span"), small = node("small"), score = node("div", "score");
    who.append(name, small);
    el.append(who, score);
    rows.set(i, { el, name, small, score });
  }
  return rows.get(i);
}

// late: nobody looked for a while, so nothing moves
function drawScores(game, late) {
  const live = !!(game && game.playing && game.scores.length);
  const scores = live ? game.scores : (game && game.last) || [];
  const names = (game && game.names) || [];
  const minutes = game ? Math.floor(game.silent / 60) : 0;
  const now = JSON.stringify([game && game.id, live, scores, names, game && game.player, game && game.ball, live && minutes >= 2 && minutes]);
  if (now === drawn) return;
  drawn = now;
  // the scores a game ends with count on from the last ones seen while it was played
  const id = game ? game.id : "", same = id === played, first = played === null;
  const numbers = scores.map((_, i) => i), box = $("score-rows");
  // who is up stands on top, then the others by number; after the game the best score does
  const list = !live ? ranked(scores) : [...numbers].sort((a, b) => (b === game.player - 1) - (a === game.player - 1) || a - b);
  const old = [...rows].filter(([i, row]) => i < scores.length && row.el.isConnected).map(([i]) => i);
  const at = same && !late && !STILL.matches ? places(box) : null, stood = [...box.children];
  for (const i of [...rows.keys()]) if (i >= scores.length) rows.delete(i);
  countScore.keep(new Set(same ? numbers : []));
  say("scores-title", !scores.length || live ? t("Scores") : t("Last game"));
  say("scores-empty", scores.length ? "" : t("No scores yet. They show here once the machine sends its first game."));
  const up = live ? game.player - 1 : -1, els = list.map((i) => rowOf(i).el);
  for (const i of numbers) {
    const row = rows.get(i);
    row.el.classList.toggle("up", i === up);
    row.name.textContent = nameOf(names, i);
    row.small.textContent = i !== up ? "" : game.ball ? t("Ball {}", game.ball) : t("Up now");
    row.small.hidden = i !== up;
  }
  order(box, els);
  for (const i of numbers) {
    const { score } = rows.get(i), fresh = first || !same || !old.includes(i);
    // a machine that only sends the scores of finished games: they count up from nothing
    if (fresh && !first && !live && !late) countScore(i, score, 0n, "0", true);
    countScore(i, score, BigInt(scores[i]), digits(scores[i]), first || (fresh && live) || late);
    if (same && !late && !STILL.matches && before[i] !== undefined && before[i] !== scores[i]) {
      score.animate([{ color: "#fff", textShadow: "0 0 18px #e8a33d" }, {}], { duration: 600, easing: "ease-out" });
    }
  }
  say("scores-old", live && minutes >= 2 ? t("Last heard from the machine {} min ago", minutes) : "");
  if (at) {
    for (const i of numbers) rise(rows.get(i).el, stood.includes(rows.get(i).el) && els.indexOf(rows.get(i).el) < stood.indexOf(rows.get(i).el));
    glide(at, box, SLIDE);
  }
  before = scores;
  played = id;
}

// the one who moves up passes in front
function rise(row, up) {
  if (!up) return;
  row.classList.add("rise");
  clearTimeout(row.rising);
  row.rising = setTimeout(() => row.classList.remove("rise"), SLIDE.ms);
}

// ---------------------------------------------------------------- the moments (PAD-2670)
const show = stage();
let look = null;                          // {game, at} of the last answer

// A picture over the whole page is in the way of someone who types, holds a photo or watches the machine's screen: they get
// the strip.
const handsFull = () => !!(watching || (document.activeElement && document.activeElement.matches("input:not([type=file])"))
  || [...champs.values()].some((card) => card.box.isConnected && !card.sent && !card.idle()));

function tell(game, ms) {
  if (STILL.matches) return;
  for (const n of gameNews(look, game, ms)) {
    const named = (game.names[n.player - 1] || (game.playing ? game.scores : game.last).length > 1) && nameOf(game.names, n.player - 1);
    if (n.kind === "ball") {
      const ball = n.ball ? t("Ball {}", n.ball) : t("Up now");
      show("ball", () => ticker($("head"), named ? [[`${ball} ${named}`], [ball, named]] : [[ball]]));
    } else if (n.kind === "mode") {
      show("mode", () => ticker($("head"), broken(n.name)));
    } else {
      const words = { head: t("Game over"), who: nameOf(game.names, n.player - 1), score: digits(n.score) }, until = performance.now() + COUNT + 100;
      show("over", async () => {
        await wait(Math.max(0, until - performance.now()));          // the last scores are seen counting up first
        await (handsFull() ? ticker($("head"), [[`${words.head} ${words.who}`], [words.head, words.who]]) : overPanel(words));
      });
    }
  }
}

// ---------------------------------------------------------------- the best scores of this title
const marks = new Map(), PICTURE = 720;    // a score's id -> its row; an old phone draws no wider picture in time
let best = null, bestDrawn = "", bestNews = watcher(), bestOf = null, held = null, landing = 0;

const crowns = crowning({ play: (c) => show("crown", () => crown(c)) });

async function crown(c) {
  if (!crowns.has(c.key)) return;          // cleared while it waited
  const words = { head: t("New high score"), game: c.game, who: c.who || t("Player {}", c.player), score: digits(c.score) };
  if (!handsFull()) { await champion(words, () => settle(c), PICTURE); return; }
  settle(c)?.show();
  await ticker($("head"), [[`${words.head} ${words.who}`], [words.head, words.who]]);
}

function markOf(p) {
  if (!marks.has(p.id)) {
    const el = node("div", "mark");
    el.append(node("span", "n"), node("span", "by"), node("span", "pts"));
    marks.set(p.id, el);
  }
  return marks.get(p.id);
}

function drawBest() {
  const top = best ? best.today : [], king = best && crowns.has(best.key) ? held : best && best.champion;
  const now = JSON.stringify([top, king]);
  if (now === bestDrawn) return;
  bestDrawn = now;
  for (const id of [...marks.keys()]) if (!top.some((p) => p.id === id)) marks.delete(id);
  order($("best-rows"), top.map((p, i) => {
    const el = markOf(p), [n, by, pts] = el.children;
    [n.textContent, by.textContent, pts.textContent] = [String(i + 1), p.who || t("Player {}", p.player), digits(p.score)];
    return el;
  }));
  $("best-today").hidden = !top.length;
  $("best-king").hidden = !king;
  $("best").hidden = !top.length && !king;
  if (!king) return;
  const [by, pts] = $("best-king").lastElementChild.children, day = new Date(`${king.day}T12:00:00`);
  $("king-title").replaceChildren(t("Champion"), node("span", "", day.toLocaleDateString(LANG, { day: "numeric", month: "short", year: "numeric" })));
  [by.textContent, pts.textContent] = [king.who || t("Player {}", king.player), digits(king.score)];
}

// New scores take their place: each flies there from its player, the others make room, the one that is out leaves.
async function land() {
  const top = best ? best.today : [], fresh = top.filter((p) => !marks.has(p.id));
  const boxes = $("best").getBoundingClientRect().bottom < 0 ? [] : [$("main"), $("best-rows")].map((box) => [box, places(box)]);
  for (const [id, el] of marks) if (top.length && !top.some((p) => p.id === id)) leaves(el);
  landing--;
  drawBest();
  fresh.forEach((p, n) => {
    const row = look.game && p.id.startsWith(look.game.id + "/") && rows.get(p.player - 1);
    if (row) arrives(marks.get(p.id), digits(p.score), row.score.getBoundingClientRect(), n * 160);
  });
  for (const [box, at] of boxes) glide(at, box, SLIDE);
  if (fresh.length) await wait(FLIGHT + 160 * fresh.length + 300);
}

// The new champion takes its place, unseen: the dots of its moment go there.
function settle(c) {
  held = best && best.champion.id === c.id ? best.champion : c;
  crowns.done(c);
  drawBest();
  const line = $("best-king").lastElementChild, rects = [...line.children].map((el) => el.getBoundingClientRect());
  if (!rects.every(onScreen)) return null;
  line.style.visibility = "hidden";
  return { who: rects[0], score: rects[1], show: () => { line.style.visibility = ""; } };
}

function takeBest(now, title) {
  if (title !== bestOf) { bestOf = title; bestNews = watcher(); crowns.drop(); }      // another machine's list is no news
  const was = best, champs = now ? [now.champion] : [];
  const { landed, crowned } = bestNews({ today: now ? [{ top: now.today }] : [], champions: champs }, performance.now());
  best = now;
  if (STILL.matches) {
    crowns.drop();
  } else {
    if (crowned.length && !crowns.has(now.key)) held = was && was.champion;
    crowns.take(crowned, champs);
    if (landed.length) { landing++; show("land", land); }
  }
  if (!landing || !now || (was && was.key !== now.key)) drawBest();
}

// ---------------------------------------------------------------- a photo for a high score
// A plain http page gets no camera of its own (browsers want https), so the phone's camera app takes it.
const champs = new Map();                 // offer id -> its card, so a photo being looked at is not redrawn away

async function smaller(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const by = Math.min(1, 1280 / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(img.naturalWidth * by));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * by));
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    return await new Promise((done, no) => canvas.toBlob((b) => (b ? done(b) : no(new Error("empty"))), "image/jpeg", 0.86));
  } finally {
    URL.revokeObjectURL(url);
  }
}

function champCard(offer) {
  const box = node("section", "champ"), said = node("p", "help"), row = node("div", "champ-row");
  const who = [offer.initials, offer.name || (offer.player ? t("Player {}", offer.player) : "")].filter(Boolean).join(" · ");
  const img = node("img"), take = node("label", "button take"), file = node("input"), label = node("span", "", t("Take a photo"));
  const send = node("button", "send", t("Use this photo")), skip = node("button", "skip", t("No photo"));
  const initials = node("input", "initials");
  const card = { box, sent: false };
  let photo = null, url = "", busy = false;
  said.setAttribute("role", "status");
  said.textContent = t("The machine shows your photo beside your score between games. It stays on your home network.");
  Object.assign(file, { type: "file", accept: "image/*" });
  file.setAttribute("capture", "user");
  take.append(label, file);
  send.type = skip.type = "button";
  img.alt = "";
  img.hidden = send.hidden = true;
  Object.assign(initials, { type: "text", maxLength: 11, spellcheck: false, autocomplete: "off", placeholder: t("Your initials") });
  initials.setAttribute("autocapitalize", "characters");
  initials.setAttribute("aria-label", t("Your initials"));
  row.append(send, take, skip);
  box.append(node("h2", "", t("New high score")), node("div", "champ-score", digits(offer.score)));
  if (who) box.append(node("div", "champ-who", who));
  box.append(img);
  if (!offer.initials) box.append(initials);
  box.append(row, said);

  file.addEventListener("change", async () => {
    const picked = file.files[0];
    file.value = "";
    if (!picked || busy) return;
    try {
      photo = await smaller(picked);
    } catch {
      said.textContent = t("That photo could not be opened.");
      return;
    }
    if (url) URL.revokeObjectURL(url);
    img.src = url = URL.createObjectURL(photo);
    img.hidden = send.hidden = false;
    box.classList.add("ready");
    label.textContent = t("Take another");
  });
  send.addEventListener("click", async () => {
    if (busy || !photo) return;
    busy = send.disabled = skip.disabled = file.disabled = true;
    said.textContent = t("Sending the photo…");
    let text = t("The photo could not be sent.");
    try {
      const res = await fetch("/p/photo", { method: "POST", cache: "no-store", body: photo, headers: {
        "X-PAD-Key": key, "Content-Type": "image/jpeg", "X-PAD-Offer": offer.id,
        "X-PAD-Initials": encodeURIComponent(initials.value) } });
      const got = await res.json();
      if (got.ok) {
        card.sent = true;
        img.remove();
        row.remove();
        initials.remove();
        URL.revokeObjectURL(url);
        box.classList.add("sent");
        said.textContent = t("Sent. The machine shows it between games.");
        setTimeout(() => { champs.delete(offer.id); box.remove(); }, 8000);
        return;
      }
      text = got.reason || text;
    } catch { /* said below */ }
    busy = send.disabled = skip.disabled = file.disabled = false;
    said.textContent = text;
  });
  skip.addEventListener("click", () => {
    if (busy) return;
    busy = true;
    if (url) URL.revokeObjectURL(url);
    box.remove();
    ask("/p/photo/skip", { offer: offer.id }).catch(() => {});
  });
  card.idle = () => !busy && !photo;
  return card;
}

function drawChamps(offers) {
  const here = new Set(offers.map((o) => o.id));
  for (const [id, card] of champs) {      // another phone took it; one with a photo in hand says so when it is sent
    if (!here.has(id) && !card.sent && (card.idle() || !card.box.isConnected)) {
      champs.delete(id);
      card.box.remove();
    }
  }
  for (const offer of [...offers].reverse()) {
    if (champs.has(offer.id)) continue;
    champs.set(offer.id, champCard(offer));
    $("champs").prepend(champs.get(offer.id).box);
  }
}

// ---------------------------------------------------------------- the winner's moment, while League night is on: the last one after a game
const nothing = () => {};
const league = follow({ settle: COUNT + 1200, draw: nothing, ending: nothing, play: (list) => show("league", () => playMoment(list, { t })) });

// ---------------------------------------------------------------- who plays
const boxes = [1, 2, 3, 4].map((n) => {
  const label = node("label", "", t("Player {}", n)), box = node("input");
  Object.assign(box, { type: "text", maxLength: 24, spellcheck: false, autocomplete: "off", enterKeyHint: n < 4 ? "next" : "done" });
  box.setAttribute("autocapitalize", "words");
  box.addEventListener("input", () => { typing = true; $("names-note").textContent = namesNote; markPicks(); });
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.isComposing || n === 4) return;
    e.preventDefault();
    boxes[n].focus();
  });
  label.append(box, node("span", "level"));
  $("names-boxes").append(label);
  return box;
});
let typing = false, saving = false, namesNote = "";

function drawNames(names) {
  const note = names.note || t("The machine shows and says each name when that player's turn starts.");
  if (note !== namesNote) {
    namesNote = note;
    $("names-note").textContent = note;
  }
  // what is being typed here stays; else the boxes follow what another phone saved
  if (!typing && !saving) boxes.forEach((box, i) => { if (box.value !== (names.names[i] || "")) box.value = names.names[i] || ""; });
  markPicks();
}

async function saveNames() {
  if (saving) return;
  saving = true;
  let text = t("The names could not be saved.");
  const sent = boxes.map((box) => box.value);
  try {
    const got = await (await ask("/p/names", { names: sent })).json();
    if (got.ok) {
      // more was typed while this was on its way: that is not saved yet
      typing = boxes.some((box, i) => box.value !== sent[i]);
      if (!typing) boxes.forEach((box, i) => { box.value = got.names[i] || ""; });
      text = t("Saved.") + " " + namesNote;
    }
  } catch { /* said below */ }
  saving = false;
  $("names-note").textContent = text;
  markPicks();
}

// ---------------------------------------------------------------- the Players list (PAD-2655)
let people = [], peopleRev = null, peopleAsked = false, levels = false, changing = false, opened = "";
const plain = (name) => name.trim().replace(/\s+/g, " ").toLowerCase();
const signed = (level) => (level > 0 ? "+" + level : level < 0 ? "\u2212" + -level : "");

// each box shows the handicap that goes with its name; a saved name that is in a box is lit
function markPicks() {
  $("names-boxes").className = levels ? "levels" : "";
  const typed = boxes.map((box) => plain(box.value));
  boxes.forEach((box, i) => {
    const who = levels && typed[i] && people.find((p) => plain(p.name) === typed[i]), at = box.nextElementSibling;
    const text = who ? signed(who.level) : "";
    if (at.textContent !== text) at.textContent = text;
  });
  for (const pick of $("names-picks").children) {
    const now = typed.includes(plain(pick.dataset.name));
    pick.className = now ? "in" : "";
    pick.setAttribute("aria-pressed", String(now));
  }
}

function pickName(name) {
  const at = boxes.findIndex((box) => plain(box.value) === plain(name));
  if (at >= 0) {                             // tapped again: they don't play, and the ones after move up
    const left = boxes.map((box) => box.value).filter((_, i) => i !== at);
    boxes.forEach((box, i) => { box.value = left[i] || ""; });
  } else {
    const free = boxes.find((box) => !box.value.trim());
    if (!free) return;
    free.value = name;
  }
  typing = true;
  markPicks();
}

async function change(one, what) {
  if (changing) return;
  changing = true;
  let text = t("The player could not be changed.");
  try {
    const got = await (await ask("/p/player", { id: one.id, ...what })).json();
    text = got.ok ? "" : got.reason || text;
  } catch { /* said below */ }
  changing = false;
  playersNote(text);
}

function playersNote(text) {
  $("players-note").textContent = text || (levels
    ? t("Each player's handicap goes to the machine with their name. + makes it easier, - makes it harder.") + " " : "") + t("New names are kept here.");
}

function person(one) {
  const row = node("div", "person"), name = node("button", "name", one.name);
  const face = one.thumb ? node("img") : node("span", "face", [...one.name][0].toUpperCase());
  if (one.thumb) Object.assign(face, { src: one.thumb, alt: "" });
  name.type = "button";
  name.setAttribute("aria-expanded", String(opened === one.id));
  name.addEventListener("click", () => { opened = opened === one.id ? "" : one.id; drawPeople(); });
  row.append(face, name);
  if (levels) {
    name.append(node("small", "", !one.level ? t("No handicap") : one.level > 0 ? t("{} easier", signed(one.level)) : t("{} harder", signed(one.level))));
    for (const [by, sign, label] of [[-1, "\u2212", t("Harder")], [1, "+", t("Easier")]]) {
      const button = node("button", "step", sign);
      button.type = "button";
      button.disabled = Math.abs(one.level + by) > 3;
      button.setAttribute("aria-label", one.name + ": " + label);
      button.addEventListener("click", () => change(one, { level: one.level + by }));
      row.append(button);
    }
  }
  if (opened === one.id) {
    const more = node("div", "more"), rename = node("button", "", t("Rename")), remove = node("button", "", t("Remove"));
    rename.type = remove.type = "button";
    rename.addEventListener("click", () => {
      const to = prompt(t("New name"), one.name);
      if (to && to.trim() && to.trim() !== one.name) change(one, { name: to });
    });
    remove.addEventListener("click", () => { if (confirm(t("Remove {} from the list?", one.name))) change(one, { remove: true }); });
    more.append(rename, remove);
    row.append(more);
  }
  return row;
}

function drawPeople() {
  $("players").hidden = $("names").hidden || !people.length;
  $("names-saved").hidden = !people.length;
  $("players-rows").replaceChildren(...people.map(person));
  $("names-picks").replaceChildren(...people.map((one) => {
    const button = node("button", "", one.name + (levels && one.level ? " " + signed(one.level) : ""));
    button.type = "button";
    button.dataset.name = one.name;
    button.addEventListener("click", () => pickName(one.name));
    return button;
  }));
  markPicks();
}

// the list has photos in it, so it is read only when the number for it in /p/state is another one
async function drawPlayers(rev, on) {
  if (on !== levels) { levels = on; drawPeople(); playersNote(""); }
  if (rev === peopleRev || peopleAsked) return;
  peopleAsked = true;
  try {
    const got = await (await ask("/p/players")).json();
    [people, peopleRev] = [got.players, got.rev];
    drawPeople();
  } catch { /* asked again in a second */ }
  peopleAsked = false;
}

// ---------------------------------------------------------------- the trophies, by player (PAD-2718)
let winners = [], winnersRev = null, winnersAsked = false;
const newTrophies = trophyNews(Infinity), openWinners = new Set();

function trophyRow(x) {
  const row = node("div", "trophy"), picture = node("img"), text = node("div");
  Object.assign(picture, { src: x.thumb || cupUrl(), alt: "" });
  picture.dataset.id = x.id;
  text.append(node("b", "", x.title), node("span", "", x.words),
    node("span", "when", new Date(x.at * 1000).toLocaleDateString(LANG, { day: "numeric", month: "short", year: "numeric" })));
  row.append(picture, text);
  return row;
}

function drawTrophies() {
  $("trophies").hidden = !winners.length;
  $("trophies-rows").replaceChildren(...winners.map((who) => {
    const el = node("details"), head = node("summary"), pictures = node("span", "won");
    el.open = openWinners.has(who.name) || winners.length === 1;
    el.addEventListener("toggle", () => { if (el.open) openWinners.add(who.name); else openWinners.delete(who.name); });
    pictures.append(...who.trophies.slice(0, 4).map((x) => Object.assign(node("img"), { src: x.thumb || cupUrl(), alt: "" })));
    if (who.trophies.length > 4) pictures.append("+" + (who.trophies.length - 4));
    head.append(node("b", "", who.name), pictures);
    el.append(head, ...who.trophies.map(trophyRow));
    return el;
  }));
}

function trophyMoment(x) {
  const words = { head: t("New trophy"), title: x.title, who: x.who, picture: x.thumb };
  const strip = () => ticker($("head"), [[`${words.head} ${x.who}`], [words.head, x.who]]);
  show("trophy " + x.id, () => (handsFull() ? strip() : earned(words, () => {
    const picture = [...document.querySelectorAll(".trophy img")].find((el) => el.dataset.id === x.id);
    if (!picture || !picture.getBoundingClientRect().width) return null;
    picture.style.visibility = "hidden";
    return { rect: picture.getBoundingClientRect(), show: () => { picture.style.visibility = ""; } };
  }, PICTURE)));
}

// the pictures are in the list, so it is read only when the number for it in /p/state is another one
async function takeTrophies(rev) {
  if (rev === winnersRev || winnersAsked) return;
  winnersAsked = true;
  try {
    const got = await (await ask("/p/trophies")).json();
    [winners, winnersRev] = [got.players, got.rev];
    const all = winners.flatMap((who) => who.trophies.map((x) => ({ ...x, who: who.name }))).sort((a, b) => b.at - a.at);
    // a phone that slept through the evening shows them in the list only
    const fresh = newTrophies(all, 0).filter((x) => Date.now() / 1000 - x.at < 600);
    for (const x of fresh) openWinners.add(x.who);
    drawTrophies();
    if (!STILL.matches) fresh.slice(-3).forEach(trophyMoment);
  } catch { /* asked again in a second */ }
  winnersAsked = false;
}

// ---------------------------------------------------------------- machines on a smart plug (PAD-2601)
let powerDrawn = "", switching = "";                    // the machine whose button was pressed here

async function power(id, on) {
  if (switching) return;
  switching = id;
  let text = t("It could not be switched.");
  const turn = async (sure) => (await ask("/p/power", { id, on, sure }, 60000)).json();
  say("power-note", on ? t("Switching on…") : t("Switching off…"));
  document.querySelectorAll("#power-rows button").forEach((b) => { b.disabled = true; });
  try {
    let got = await turn(false);
    if (got.ask) got = confirm(got.reason) ? await turn(true) : { ok: true };
    text = got.ok ? "" : got.reason || text;
  } catch { /* said below */ }
  switching = powerDrawn = "";
  say("power-note", text);
}

function drawPower(list) {
  $("power").hidden = !list.length;
  const now = JSON.stringify(list);
  if (switching || now === powerDrawn) return;
  powerDrawn = now;
  $("power-rows").replaceChildren(...list.map((m) => {
    const row = node("div", "plug"), who = node("div", "who", m.name);
    const at = m.next && new Date(m.next[0] * 1000).toLocaleString(LANG, { weekday: "short", hour: "2-digit", minute: "2-digit" });
    const small = m.why ? t("Plug not answering") : m.waiting ? t("Goes off when the game is over")
      : !at ? "" : m.next[1] ? t("Goes on {}", at) : t("Goes off {}", at);
    if (small) who.append(node("small", "", small));
    const pair = node("div", "onoff");
    for (const [on, label] of [[true, t("On")], [false, t("Off")]]) {
      const button = node("button", m.on === on ? "now" : "", label);
      button.type = "button";
      button.disabled = !!m.going;
      button.setAttribute("aria-label", m.name + ": " + label);
      button.setAttribute("aria-pressed", m.on === on ? "true" : "false");
      button.addEventListener("click", () => { if (m.on !== on) power(m.id, on); });
      pair.append(button);
    }
    row.append(who, pair);
    return row;
  }));
}

// ---------------------------------------------------------------- house rules (PAD-2777)
let rulesDrawn = "", ruling = false, asked = null;       // asked: the machine and set that wait for the PIN

function closePin() {
  asked = null;
  $("rules-digits").value = "";
  $("rules-pin").hidden = true;
}

async function rules(id, set, pin) {
  if (ruling) return;
  ruling = true;
  let text = t("It could not be switched.");
  const turn = async (sure) => (await ask("/p/rules", { id, set, sure, pin }, 150000)).json();
  say("rules-note", t("Switching… The machine's game starts again, which takes about a minute."));
  document.querySelectorAll("#rules button").forEach((b) => { b.disabled = true; });
  try {
    let got = await turn(false);
    if (got.ask) got = confirm(got.reason) ? await turn(true) : { ok: true };
    text = got.ok ? got.said : got.reason || text;
  } catch { /* said below */ }
  ruling = false;
  rulesDrawn = "";
  document.querySelectorAll("#rules button").forEach((b) => { b.disabled = false; });
  say("rules-note", text);
}

function drawRules(state) {
  $("rules").hidden = !state.machines.length;
  const now = JSON.stringify(state);
  if (ruling || now === rulesDrawn) return;
  rulesDrawn = now;
  if (asked && !state.pin) closePin();
  $("rules-rows").replaceChildren(...state.machines.map((m) => {
    const row = node("div", "ruled"), who = node("div", "who", m.name), sets = node("div", "sets");
    const on = state.sets.find((s) => s.id === m.on);
    who.append(node("small", "", t("On now: {}", on ? on.name : t("None of these"))));
    for (const s of state.sets) {
      const button = node("button", s === on ? "now" : "", s.name);
      button.type = "button";
      button.disabled = !!m.going;
      button.setAttribute("aria-label", m.name + ": " + s.name);
      button.setAttribute("aria-pressed", s === on ? "true" : "false");
      button.addEventListener("click", () => {
        if (s === on) return;
        say("rules-note", "");
        if (!state.pin) { rules(m.id, s.id); return; }
        asked = [m.id, s.id];
        $("rules-ask").textContent = m.name + ": " + t("Type the Play times PIN.");
        $("rules-go").textContent = t("Switch to {}", s.name);
        $("rules-pin").hidden = false;
        $("rules-digits").value = "";
        $("rules-digits").focus();
      });
      sets.append(button);
    }
    row.append(who, sets);
    return row;
  }));
}

$("rules-pin").addEventListener("submit", (e) => {
  e.preventDefault();
  const pin = $("rules-digits").value.trim(), to = asked;
  if (!to || !pin) return;
  closePin();
  rules(to[0], to[1], pin);
});
$("rules-no").addEventListener("click", closePin);

// ---------------------------------------------------------------- the machine's screen
let watching = null;                      // {view} while the screen shows, or is being asked for

function screenOff(reason) {
  const was = watching;
  watching = null;
  if (was && was.view) ask("/p/screen/close", { view: was.view }).catch(() => {});
  const img = $("picture");
  img.hidden = true;
  if (img.src) URL.revokeObjectURL(img.src);
  img.removeAttribute("src");
  $("screen-button").textContent = t("Show the screen");
  say("screen-note", reason);
}

async function screenOn() {
  const mine = watching = { view: "" };
  $("screen-button").textContent = t("Hide the screen");
  say("screen-note", t("Connecting to the machine…"));
  let reason = t("The screen could not be shown.");
  try {
    const got = await (await ask("/p/screen/open", {}, 20000)).json();
    mine.view = got.view;
    if (watching !== mine) {              // hidden while it was being asked for
      if (got.view) ask("/p/screen/close", { view: got.view }).catch(() => {});
      return;
    }
    if (!got.ok) return screenOff(got.reason || reason);
    for (let seq = 0; watching === mine;) {
      const res = await ask("/p/screen?view=" + got.view + "&after=" + seq, null, 12000);
      if (watching !== mine) return;
      if (res.status === 204) continue;
      if (res.status === 410) return screenOff((await res.json()).reason);
      if (!res.ok) return screenOff(reason);
      seq = Number(res.headers.get("X-Frame"));
      const url = URL.createObjectURL(await res.blob());
      if (watching !== mine) return URL.revokeObjectURL(url);
      const img = $("picture"), old = img.src;
      img.src = url;
      await img.decode().catch(() => {});
      if (old) URL.revokeObjectURL(old);
      if (watching !== mine) return;
      img.hidden = false;
      say("screen-note", "");
    }
  } catch {
    if (watching === mine) screenOff(reason);
  }
}

// ---------------------------------------------------------------- the coin-door buttons
let pressing = false, sure = false, words = "";

async function press(button, name) {
  if (pressing) return;
  pressing = true;
  button.classList.add("down");
  let text = t("The button could not be pressed.");
  try {
    let got = await (await ask("/p/press", { name, sure }, 30000)).json();
    if (got.ask && confirm(got.reason)) {        // a game that can't tell if its coin door is open
      sure = true;
      got = await (await ask("/p/press", { name, sure }, 30000)).json();
    }
    text = got.ok ? t("Pressed.") : got.reason || text;
  } catch { /* said below */ }
  pressing = false;
  button.classList.remove("down");
  $("buttons-note").textContent = text;
}

function drawButtons(list) {
  const row = $("button-row");
  if (row.childElementCount === list.length) return;
  row.replaceChildren(...list.map(([name, label]) => {
    const button = node("button", "", label);
    button.type = "button";
    button.addEventListener("click", () => press(button, name));
    return button;
  }));
}

// ---------------------------------------------------------------- once a second, while the page is looked at
function draw(state) {
  $("title").textContent = state.title;
  document.title = state.title;
  const game = state.scores;
  say("modes", game && game.modes.join(", "));
  $("scores").hidden = !state.parts.scores;
  $("names").hidden = !state.parts.scores;
  $("screen").hidden = !state.parts.screen;
  $("buttons").hidden = !state.parts.buttons;
  const at = performance.now(), ms = look ? at - look.at : Infinity;
  drawScores(game, ms > GAP);
  tell(game, ms);
  look = { game, at };
  takeBest(state.parts.scores ? state.best : null, game ? game.game : "");
  drawChamps(state.offers);
  league(state.night);
  drawNames(state.names);
  drawPlayers(state.players, state.levels);
  takeTrophies(state.trophies);
  drawRules(state.rules);
  drawPower(state.power);
  if (state.buttons_words.join() !== words) {
    words = state.buttons_words.join();
    sure = false;                              // another machine
    [$("buttons-title").textContent, $("buttons-note").textContent] = state.buttons_words;
  }
  drawButtons(state.parts.buttons ? state.buttons : []);
  if (!state.parts.screen && watching) screenOff("");
  say("note", state.note);
  $("main").hidden = false;
  $("main").className = "";
}

async function tick() {
  let missed = 0;
  for (;;) {
    if (!key) {
      say("note", t("Open this page by scanning the code on the app's Phone page."));
    } else if (!document.hidden) {
      try {
        const res = await ask("/p/state");
        if (res.status === 403) {
          say("note", t("This link has been replaced. Scan the code on the app's Phone page again."));
          $("main").hidden = true;
        } else if (res.ok) {
          draw(await res.json());
          missed = 0;
        } else {
          missed += 1;
        }
      } catch {
        missed += 1;
      }
      if (missed >= 2) {
        say("note", t("Can't reach the app. The page comes back when the app is open and this phone is on the same network."));
        $("main").className = "away";
      }
    }
    await wait(1000);
  }
}

$("best-title").textContent = t("Today's best");
$("names-title").textContent = t("Player names");
$("names-save").textContent = t("Save the names");
$("names-clear").textContent = t("Clear");
$("names-form").addEventListener("submit", (e) => { e.preventDefault(); document.activeElement.blur(); saveNames(); });
$("names-clear").addEventListener("click", () => { boxes.forEach((box) => { box.value = ""; }); saveNames(); });
$("names-tap").textContent = t("Tap a saved name to add it.");
$("players-title").textContent = t("Players");
$("trophies-title").textContent = t("Trophies");
playersNote("");
$("power-title").textContent = t("Power");
$("rules-title").textContent = t("House rules");
$("rules-digits").placeholder = t("PIN");
$("rules-no").textContent = t("Cancel");
$("screen-title").textContent = t("Machine screen");
$("screen-button").textContent = t("Show the screen");
$("screen-help").textContent = t("The screen takes much of the machine's Wi-Fi, so hide it during a game that matters.");
$("screen-button").addEventListener("click", () => (watching ? screenOff("") : screenOn()));
document.addEventListener("visibilitychange", () => { if (document.hidden && watching) screenOff(""); });
window.addEventListener("hashchange", () => { key = readKey(); });
tick();
