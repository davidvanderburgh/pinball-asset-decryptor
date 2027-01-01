// PAD-2313 Use part of a song: keep a stretch of a song as one sound's replacement. Python (webui/song_cut.py) reads
// the song and saves the part; this draws it and plays it round and round (PAD-2728). It is open while the audio tab's "song_cut"
// key (v) is set, so Python opens and closes it.

import { html, useEffect, useLayoutEffect, useRef, useState, Button, Check, Modal, Note, Spinner, call, cx, mediaUrl } from "../core/ui.js";
import { TimeBox, useKept } from "../core/kept.js";
import { SongLoop } from "../core/songloop.js";
import { WaveBand, useLevels } from "../core/soundmeter.js";
import { madeLong, showTime, startAt, usualGap } from "../core/songtime.js";
import { SHORTEST } from "./voice.js";

const T = {
  start: "Where the part starts in the song, in minutes and seconds, such as 1:05.5.",
  length: "How much of the song to keep, in minutes and seconds, such as 0:29.",
  fit: "Makes the part as long as the sound it replaces.",
  pick: "Opens another song in this window.",
  use: "Saves the part and makes it the sound's replacement. Your own file is not changed.",
  snap: "The ends and the part land on a beat when you drag them. Hold Alt to put them anywhere.",
  none: "No steady beat was found in this song, so the ends go anywhere.",
  finding: "Finding the beat…",
};
const TICK_GAP = 5;      // pixels between two beat marks at the least: closer together they are a smear

function Beats({ beats, total }) {
  const root = useRef(null);
  const [wide, setWide] = useState(0);
  useLayoutEffect(() => {
    const see = () => setWide(root.current.clientWidth);
    see();
    const ro = new ResizeObserver(see);
    ro.observe(root.current);
    return () => ro.disconnect();
  }, []);
  const show = (usualGap(beats) / total) * wide >= TICK_GAP;
  return html`<span class="cut-beats" ref=${root} aria-hidden="true">
    ${show ? beats.map((b) => html`<i key=${b} style=${`left:${(b / total) * 100}%`}></i>`) : null}</span>`;
}

// the song, with a handle at each end of the part. Play goes round the part until Stop, also while it is being moved.
// beats: where the handles land, or null
function CutWave({ song, part, setPart, beats, snap }) {
  const box = useRef(null), loop = useRef(null);
  const [playing, setPlaying] = useState(false);
  const total = song.seconds;
  const { cur, handles, offs, band } = useKept({ box, part, setPart, total, by: 0.1, least: SHORTEST, onGrab: () => {}, beats: snap ? beats : null });
  const levels = useLevels("audio.levels", song.path, song.id);
  const at = (t) => box.current && box.current.style.setProperty("--at", Math.max(0, Math.min(1, t / total)).toFixed(5));
  const stop = () => { if (loop.current) loop.current.stop(); setPlaying(false); };
  const play = async () => {
    const l = loop.current;
    setPlaying(true);
    if (!await l.play(cur.current) && loop.current === l) setPlaying(false);
  };
  useEffect(() => {
    const l = loop.current = new SongLoop(mediaUrl(song.path), { onFail: () => setPlaying(false) });
    return () => { loop.current = null; l.close(); };
  }, [song.path]);
  useEffect(() => { if (loop.current) loop.current.setPart(part); }, [part.start, part.end]);
  useEffect(() => {
    if (!playing) return undefined;
    let round = 0, raf = requestAnimationFrame(function step() {
      const now = loop.current && loop.current.now();
      if (now) {
        at(now.t);
        if (now.round > round && box.current) {        // over the join: both ends light up
          for (const h of box.current.querySelectorAll(".vs-handle")) { h.classList.remove("join"); void h.offsetWidth; h.classList.add("join"); }
        }
        round = now.round;
      }
      raf = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(raf);
  }, [playing]);
  useLayoutEffect(() => { if (!playing) at(part.start); }, [part.start, playing]);
  return html`<div class="row vs-take">
    <${Button} icon=${playing ? "stop" : "play"} onClick=${() => (playing ? stop() : play())}>${playing ? "Stop" : "Play"}<//>
    <div class=${cx("vs-wave cut-wave", playing && "on")} ref=${box} style=${`--from:${(part.start / total).toFixed(5)}`}>
      ${levels ? html`<${WaveBand} data=${levels} />` : null}
      ${beats ? html`<${Beats} beats=${beats} total=${total} />` : null}
      ${offs}
      ${playing ? html`<i class="aud-head"></i>` : null}
      ${band}
      ${handles}
    </div></div>`;
}

export function SongCutModal({ v }) {
  const [parts, setParts] = useState({});
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [snap, setSnap] = useState(true);
  const song = v.song, busy = !!v.busy;
  const part = song ? (parts[song.id] || { start: song.start, end: song.end }) : null;
  const setPart = (p) => { setErr(""); setParts((all) => ({ ...all, [song.id]: p })); };
  const close = () => call("audio.cut_close");
  useEffect(() => { setErr(""); }, [song && song.id]);
  const use = async () => {
    setSaving(true);
    const got = await call("audio.cut_use", part.start, part.end);
    setSaving(false);
    if (got !== true) setErr(got || "The part could not be saved.");
  };
  const found = song && v.beats && v.beats.id === song.id ? v.beats.at : null;      // null: still looking
  const beats = found && found.length ? found : null;
  const kept = part ? part.end - part.start : 0;
  const error = err || v.error;
  return html`<${Modal} title=${`Use part of a song: ${v.slot}`} icon="audio" cls="vs-modal" sticky onClose=${close}
    footer=${html`<${Button} kind="ghost" icon="file" title=${T.pick} disabled=${busy || saving} onClick=${() => call("audio.cut_pick")}>Choose another song…<//>
      <span class="grow"></span><${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" title=${T.use} disabled=${!part || busy} busy=${saving} onClick=${use}>Use in this slot<//>`}>
    <div class="vs-body">
      <div class="row cut-song"><b>${v.name || ""}</b>${song && !busy ? html`<span class="mono muted nw">${showTime(song.seconds)}</span>` : null}</div>
      ${busy ? html`<div class="row vs-line"><${Spinner} /><span>Reading the song…</span></div>`
        : song ? html`<${CutWave} key=${song.id} song=${song} part=${part} setPart=${setPart} beats=${beats} snap=${snap} />
          <div class="row vs-line">
            <${TimeBox} id="cut-start" label="Starts at" title=${T.start} value=${part.start}
              onSet=${(t) => setPart(startAt(part, t, song.seconds, SHORTEST))} />
            <${TimeBox} id="cut-length" label="Length" title=${T.length} value=${kept}
              onSet=${(t) => setPart(madeLong(part, t, song.seconds, SHORTEST))} />
            <span class="grow"></span>
            ${v.stock ? html`<${Button} title=${T.fit} disabled=${song.seconds <= v.stock || Math.abs(kept - v.stock) < 0.005}
              onClick=${() => setPart(madeLong(part, v.stock, song.seconds, SHORTEST))}>As long as the original<//>` : null}
          </div>
          <div class="row vs-line"><${Check} checked=${snap && !!beats} disabled=${!beats} label="Snap to the beat" title=${T.snap} onChange=${setSnap} />
            ${beats ? null : html`<span class="small muted">${found ? T.none : T.finding}</span>`}</div>
          <div class="small muted">${v.stock ? html`<span>${`The original is ${showTime(v.stock)} long.`}</span> ` : null}
            ${v.limit && kept > v.limit + 0.02 ? html`<span class="vs-warn">${`The build cuts it to ${showTime(v.limit)}.`}</span> ` : null}
            <span>Drag the ends to change the length, or drag the part between them to move it along the song.</span></div>` : null}
      ${error ? html`<${Note} kind="err">${error}<//>` : null}
    </div><//>`;
}
