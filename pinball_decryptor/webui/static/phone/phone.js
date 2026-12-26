// PAD-2292: the phone page. Served on its own (core/phone_page.py), with the app's number counter and winner's moment.
// Everything it says is in PAGE_TEXT there, which also sends the words in the app's language.
import { counter } from "./countup.js";
import { follow, playMoment } from "./moment.js";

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
let drawn = "", before = [], played = null;              // played: the game the scores before are of

function drawScores(game) {
  const box = $("scores");
  const live = !!(game && game.playing && game.scores.length);
  const scores = live ? game.scores : (game && game.last) || [];
  const names = (game && game.names) || [];
  const minutes = game ? Math.floor(game.silent / 60) : 0;
  const now = JSON.stringify([live, scores, names, game && game.player, game && game.ball, live && minutes >= 2 && minutes]);
  if (now === drawn) return;
  drawn = now;
  // the scores a game ends with count on from the last ones seen while it was played
  const same = !!game && game.game === played && before.length === scores.length, first = played === null;
  if (!same) countScore.keep(new Set());
  const numbers = [];
  box.replaceChildren(node("h2", "", !scores.length || live ? t("Scores") : t("Last game")));
  if (!scores.length) {
    box.append(node("p", "empty", t("No scores yet. They show here once the machine sends its first game.")));
  }
  scores.forEach((score, i) => {
    const up = live && game.player === i + 1;
    const row = node("div", up ? "player up" : "player");
    const who = node("div", "who", names[i] || t("Player {}", i + 1));
    if (up) who.append(node("small", "", game.ball ? t("Ball {}", game.ball) : t("Up now")));
    const number = node("div", same && before[i] !== score ? "score moved" : "score");
    numbers.push([i, number, BigInt(score), digits(score)]);
    row.append(who, number);
    box.append(row);
  });
  if (live && minutes >= 2) {
    box.append(node("p", "help", t("Last heard from the machine {} min ago", minutes)));
  }
  for (const [i, el, value, text] of numbers) countScore(i, el, value, text, first || !same);
  before = scores;
  played = game ? game.game : "";
}

// ---------------------------------------------------------------- the winner's moment, while League night is on
const nothing = () => {};
const league = follow({ settle: COUNT + 300, draw: nothing, ending: nothing, play: (list) => playMoment(list, { t }) });

// ---------------------------------------------------------------- who plays
const boxes = [1, 2, 3, 4].map((n) => {
  const label = node("label", "", t("Player {}", n)), box = node("input");
  Object.assign(box, { type: "text", maxLength: 24, spellcheck: false, autocomplete: "off", enterKeyHint: n < 4 ? "next" : "done" });
  box.setAttribute("autocapitalize", "words");
  box.addEventListener("input", () => { typing = true; $("names-note").textContent = namesNote; });
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.isComposing || n === 4) return;
    e.preventDefault();
    boxes[n].focus();
  });
  label.append(box);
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
}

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
  drawScores(game);
  league(state.night);
  drawNames(state.names);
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

$("names-title").textContent = t("Player names");
$("names-save").textContent = t("Save the names");
$("names-clear").textContent = t("Clear");
$("names-form").addEventListener("submit", (e) => { e.preventDefault(); document.activeElement.blur(); saveNames(); });
$("names-clear").addEventListener("click", () => { boxes.forEach((box) => { box.value = ""; }); saveNames(); });
$("screen-title").textContent = t("Machine screen");
$("screen-button").textContent = t("Show the screen");
$("screen-help").textContent = t("The screen takes much of the machine's Wi-Fi, so hide it during a game that matters.");
$("screen-button").addEventListener("click", () => (watching ? screenOff("") : screenOn()));
document.addEventListener("visibilitychange", () => { if (document.hidden && watching) screenOff(""); });
window.addEventListener("hashchange", () => { key = readKey(); });
tick();
