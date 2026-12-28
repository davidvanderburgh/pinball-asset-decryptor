// PAD-2608: the overlay for a stream (a Browser source in OBS). It stays with one machine until its game is over, shows
// the final scores for a while, and is empty when nobody plays. ?machine=<address> keeps it to one machine.
// It goes on while the page is hidden: OBS may call a source that is not on the air just that.
import { $, t, say, node, digits, countScore, nameOf, follow } from "./live.js";

const ONLY = new URLSearchParams(location.search).get("machine");
const FINAL = 30;                         // seconds the final scores stay
let mine = "", hide = 0;

const done = (m) => !m.playing && m.last.length > 0 && m.ended !== null && m.ended < FINAL;

function pick(machines) {
  const list = ONLY ? machines.filter((m) => m.id === ONLY) : machines;
  const now = list.find((m) => m.id === mine);
  if (now && (now.playing || done(now))) return now;
  const newest = (a, b) => a.silent - b.silent;
  return list.filter((m) => m.playing).sort(newest)[0] || list.filter(done).sort(newest)[0] || null;
}

function drawPlayers(m, scores) {
  const box = $("players");
  while (box.children.length > scores.length) box.lastChild.remove();
  const top = m.playing || scores.length < 2 ? null : scores.map(BigInt).reduce((a, b) => (b > a ? b : a));
  scores.forEach((score, i) => {
    let el = box.children[i];
    const fresh = !el || el.dataset.machine !== m.id;
    if (!el) {
      el = node("div");
      el.append(node("span", "who"), node("span", "score"));
      box.append(el);
    }
    el.dataset.machine = m.id;
    el.className = (m.playing ? m.player === i + 1 : top !== null && BigInt(score) === top) ? "up" : "";
    say(el.firstChild, nameOf(m.names, i));
    countScore(String(i), el.lastChild, BigInt(score), digits(score), fresh);
  });
  box.className = scores.length > 4 ? "many" : "";
}

function draw(state) {
  const m = pick(state.machines);
  clearTimeout(hide);
  $("game").hidden = !m;
  mine = m ? m.id : "";
  if (!m) return;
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
follow(draw, (seconds) => { if (seconds > 12) $("game").hidden = true; });
