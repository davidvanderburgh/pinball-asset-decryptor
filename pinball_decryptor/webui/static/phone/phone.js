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

// ---------------------------------------------------------------- the winner's moment, while League night is on
const nothing = () => {};
const league = follow({ settle: COUNT + 300, draw: nothing, ending: nothing, play: (list) => playMoment(list, { t }) });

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
  drawChamps(state.offers);
  league(state.night);
  drawNames(state.names);
  drawPlayers(state.players, state.levels);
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

$("names-title").textContent = t("Player names");
$("names-save").textContent = t("Save the names");
$("names-clear").textContent = t("Clear");
$("names-form").addEventListener("submit", (e) => { e.preventDefault(); document.activeElement.blur(); saveNames(); });
$("names-clear").addEventListener("click", () => { boxes.forEach((box) => { box.value = ""; }); saveNames(); });
$("names-tap").textContent = t("Tap a saved name to add it.");
$("players-title").textContent = t("Players");
playersNote("");
$("power-title").textContent = t("Power");
$("screen-title").textContent = t("Machine screen");
$("screen-button").textContent = t("Show the screen");
$("screen-help").textContent = t("The screen takes much of the machine's Wi-Fi, so hide it during a game that matters.");
$("screen-button").addEventListener("click", () => (watching ? screenOff("") : screenOn()));
document.addEventListener("visibilitychange", () => { if (document.hidden && watching) screenOff(""); });
window.addEventListener("hashchange", () => { key = readKey(); });
tick();
