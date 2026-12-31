// PAD-2608: the overlay for a stream (a Browser source in OBS). It stays with one machine until its game is over, shows
// the final scores for a while, and is empty when nobody plays. ?machine=<address> keeps it to one machine.
// It goes on while the page is hidden: OBS may call a source that is not on the air just that.
import { $, t, say, node, digits, countScore, nameOf, follow } from "./live.js";
import { places, glide } from "./listmove.js";
import { AFTER, banner, crowning, goesOn, ranked, watcher } from "./moments.js";
import { trophyNews } from "./trophymoment.js";

const ONLY = new URLSearchParams(location.search).get("machine");
const FINAL = 30;                         // seconds the final scores stay
const STILL = matchMedia("(prefers-reduced-motion: reduce)");      // PAD-2657: then every change is there at once
const SLIDE = { ms: 600, easing: "cubic-bezier(.3, 0, .2, 1)" };
let mine = "", hide = 0, followed = ONLY || "", drawn = null;

const done = (m) => !m.playing && m.last.length > 0 && m.ended !== null && m.ended < FINAL;

function pick(machines) {
  const list = ONLY ? machines.filter((m) => m.id === ONLY) : machines;
  const now = list.find((m) => m.id === mine);
  if (now && (now.playing || done(now))) return now;
  const newest = (a, b) => a.silent - b.silent;
  return list.filter((m) => m.playing).sort(newest)[0] || list.filter(done).sort(newest)[0] || null;
}

function drawPlayers(m, scores) {
  const box = $("players"), order = ranked(scores);
  const same = drawn && drawn.id === m.id && goesOn(drawn, scores);
  drawn = { id: m.id, playing: m.playing, scores };
  // a box belongs to a player and stands where the score is: the leader first
  const had = new Map([...box.children].map((el) => [Number(el.dataset.player), el]));
  for (const [i, el] of had) if (i >= scores.length) { el.remove(); had.delete(i); }
  const before = [...had.keys()], now = order.filter((i) => had.has(i));
  const slides = same && !STILL.matches && !before.every((i, n) => i === now[n]);
  const was = slides && places(box);
  const top = m.playing || scores.length < 2 ? null : scores.map(BigInt).reduce((a, b) => (b > a ? b : a));
  scores.forEach((score, i) => {
    let el = had.get(i);
    const fresh = !el || el.dataset.machine !== m.id;
    if (!el) {
      el = node("div");
      el.dataset.player = i;
      el.append(node("span", "who"), node("span", "score"));
      had.set(i, el);
    }
    el.dataset.machine = m.id;
    el.classList.toggle("up", m.playing ? m.player === i + 1 : top !== null && BigInt(score) === top);
    say(el.firstChild, nameOf(m.names, i));
    countScore(String(i), el.lastChild, BigInt(score), digits(score), fresh);
  });
  if (order.some((i, n) => box.children[n] !== had.get(i))) box.append(...order.map((i) => had.get(i)));
  box.className = scores.length > 4 ? "many" : "";
  if (!slides) return;
  for (const i of now) if (now.indexOf(i) < before.indexOf(i)) had.get(i).classList.add("rise");
  clearTimeout(box.rising);
  box.rising = setTimeout(() => { for (const el of box.children) el.classList.remove("rise"); }, SLIDE.ms);
  glide(was, box, SLIDE);
}

// ---------------------------------------------------------------- a new champion on the machine this overlay stays with
const news = watcher();
let turn = Promise.resolve();              // one line at a time
const inTurn = (go) => (turn = turn.then(go, go)), newTrophies = trophyNews();
const crowns = crowning({
  play: (c) => inTurn(() => banner($("banner"), { head: t("New champion"), who: c.who || t("Player {}", c.player), score: digits(c.score) })),
});

function heard(state) {
  const { crowned } = news(state, performance.now());
  draw(state);
  for (const x of newTrophies(state.trophies, performance.now())) {      // PAD-2718: whatever machine it was earned on
    if (!STILL.matches) setTimeout(() => inTurn(() => banner($("banner"), { head: t("New trophy"), who: x.who, score: x.title })), AFTER + 500);
  }
  if (STILL.matches) crowns.drop();
  else crowns.take(crowned.filter((c) => c.from === followed), state.champions);
}

function draw(state) {
  const m = pick(state.machines);
  clearTimeout(hide);
  $("game").hidden = !m;
  mine = m ? m.id : "";
  if (!m) { drawn = null; return; }
  followed = m.id;
  const scores = m.playing ? m.scores : m.last;
  say($("title"), m.game);
  say($("ball"), !m.playing ? t("Final scores") : m.ball ? t("Ball {}", m.ball) : "");
  const modes = $("modes");
  if (modes.dataset.on !== m.modes.join("\n")) {
    modes.dataset.on = m.modes.join("\n");
    modes.replaceChildren(...m.modes.map((mode) => node("i", "", mode)));
  }
  drawPlayers(m, scores);
  if (!m.playing) hide = setTimeout(() => draw({ machines: state.machines.map((x) => ({ ...x, ended: x.ended === null ? null : FINAL })) }),
    (FINAL - m.ended) * 1000);
}

// viewers never see a message about the app: a short gap shows the last scores, a long one nothing
follow(heard, (seconds) => { if (seconds > 12) $("game").hidden = true; });
