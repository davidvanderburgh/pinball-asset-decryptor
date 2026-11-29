// vm_run.mjs - vmrun's twin on WebAssembly (PAD-1657): same arguments, same lines out,
// so a test can hold the two side by side.
//   node vm_run.mjs WASM PACK [--inputs FILE | --bot] [--record FILE] [--seed N] [--level N] [--max N] [--dump N] [--quiet] [--clip N] [--card N] [--audio-offset MS]
//   ... [--pays FILE] [--mult N] [--length PCT]   (PAD-1668: a "PAYS ..." line before END, as vmrun's)
//   node vm_run.mjs WASM PACK --seek PHASE --at S1,S2,... [--endless]   (PAD-1664: the editor's scrub, through its snapshots)
import { readFileSync, writeFileSync } from "node:fs";
import { VideoModeEngine } from "./vm_engine.js";

const argv = process.argv.slice(2);
const opt = { seed: 1, level: 0, max: 200000, dump: 0, clip: 120, bot: false, quiet: false };
const pos = [];
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === "--bot") opt.bot = true;
  else if (a === "--quiet") opt.quiet = true;
  else if (a === "--endless") opt.endless = true;
  else if (a === "--time") opt.time = true;
  else if (a === "--band-phase") (opt.band_phase = opt.band_phase || []).push(argv[++i].split(":").map(Number));
  else if (a === "--mono") opt.mono = true;
  else if (["--inputs", "--record", "--seed", "--level", "--max", "--dump", "--clip", "--card", "--seek", "--at", "--audio-offset",
            "--pays", "--mult", "--length", "--dots", "--dots-at", "--band"].includes(a)) opt[a.slice(2).replace(/-/g, "_")] = argv[++i];
  else pos.push(a);
}
const vm = await VideoModeEngine.create(readFileSync(pos[0]));
const err = vm.load(readFileSync(pos[1]));
if (err) { console.log(`LOADERR ${err} at=${vm.errAt()}`); process.exit(3); }
if (opt.audio_offset !== undefined) vm.audioOffset(Number(opt.audio_offset));
if (opt.seek !== undefined) {
  const lines = [], ms = [];
  for (const s of String(opt.at || "0").split(",")) {
    const t0 = performance.now();
    if (vm.seek(Number(opt.seek), Number(s), opt.endless ? 2 : 0) < 0) { console.log("LOADERR 5 at=phase"); process.exit(3); }
    const w = vm.drawWords();
    ms.push(performance.now() - t0);
    if (!opt.time) lines.push(`D ${Number(s)} ` + Array.from(w, (v) => (v >>> 0).toString(16)).join(" "));
  }
  // --time: how long each seek took with its draw list read, first (the snapshots made) and the rest
  if (opt.time) lines.push(`SEEKTIME n=${ms.length} first_ms=${ms[0].toFixed(2)} rest_avg_ms=${(ms.slice(1).reduce((a, b) => a + b, 0) / Math.max(1, ms.length - 1)).toFixed(3)} rest_max_ms=${Math.max(0, ...ms.slice(1)).toFixed(3)}`);
  process.stdout.write(lines.join("\n") + "\n");
  process.exit(0);
}
if (opt.pays !== undefined) {
  const b = readFileSync(opt.pays);
  if (!vm.paysLoad(new Int32Array(b.buffer, b.byteOffset, b.length >> 2))) { console.log("PAYSERR"); process.exit(3); }
}
if (opt.mult !== undefined) vm.paysMult(Number(opt.mult));
if (opt.length !== undefined && Number(opt.length) !== 100) vm.lengthPct(Number(opt.length));
if (opt.card !== undefined) {
  if (!vm.startAt(Number(opt.seed), Number(opt.level), Number(opt.card))) { console.log("LOADERR 5 at=card"); process.exit(3); }
} else vm.start(Number(opt.seed), Number(opt.level));
vm.botInit(Number(opt.clip));
const inputs = opt.inputs ? readFileSync(opt.inputs) : new Uint8Array(0);
const rec = [];
let out = [];
// PAD-1676: the dots renderer, as vmrun's --dots: "DOTS n fnv" once n steps have run
const dotsAt = new Set(String(opt.dots_at || "").split(",").filter(Boolean).map(Number));
if (opt.dots) {
  vm.dotsLoad(new Uint8Array(readFileSync(opt.dots)));
  vm.dotsPanel(Number(opt.band ?? 214), opt.mono ? 1 : 0, 0xFF8C1A, opt.band_phase || []);
}
const fnv = (b) => { let h = 2166136261; for (const v of b) { h ^= v; h = Math.imul(h, 16777619) >>> 0; } return h.toString(16).padStart(8, "0"); };
let step = 0, running = true;
const max = Number(opt.max), dump = Number(opt.dump);
while (running && step < max) {
  const input = opt.bot ? vm.botInput() : step < inputs.length ? inputs[step] : 0;
  rec.push(input);
  running = vm.step(input);
  if (!opt.quiet) {
    for (const e of vm.events()) out.push(`E ${step} ${e.type} ${e.a} ${e.b} ${e.c}`);
    for (const c of vm.cues()) out.push(`C ${step} ${c.sound} ${c.op} ${c.duck} ${c.fade}`);
  }
  if (dump && (step % dump === 0 || !running)) {
    const w = vm.drawWords();
    out.push(`D ${step} ` + Array.from(w, (v) => (v >>> 0).toString(16)).join(" "));
  }
  step++;
  if (opt.dots && dotsAt.has(step)) out.push(`DOTS ${step} ${fnv(vm.dots())}`);
  if (out.length > 4096) { process.stdout.write(out.join("\n") + "\n"); out = []; }
}
if (opt.record) writeFileSync(opt.record, Uint8Array.from(rec));
if (opt.pays !== undefined || (opt.mult !== undefined && Number(opt.mult) !== 1)) {
  const p = vm.pays();
  out.push(`PAYS points=${p.points} add_a_balls=${p.add_a_balls} extra_balls=${p.extra_balls} jackpots=${p.jackpots} multiplier=${p.multiplier} saved=${p.saved_set} phases_won=${p.phases_won} phases_lost=${p.phases_lost} won_mask=${p.won_mask} lost_mask=${p.lost_mask} kills=${p.kills} pickups=${p.pickups} best_combo=${p.best_combo} flawless=${p.flawless} outcome=${p.outcome}`);
}
out.push(`END steps=${step} hash=${vm.hash()} outcome=${vm.outcome()} score=${vm.score()}`);
process.stdout.write(out.join("\n") + "\n");
