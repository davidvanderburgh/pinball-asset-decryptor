// The parts a window puts together (the Cutting room, PAD-2667; the Mix desk, PAD-2780), while the hand changes them: the
// page has its own copy, Python hears of a change once the hand is still, and one step of Undo is one of those.

import { useEffect, useRef, useState, call } from "./ui.js";

const SEND = 250;               // ms without a change before Python hears of it

// *value*: the parts as Python has them, taken over when *seq* has moved on. *rpc*: what hears of a change, with all of them.
// *onTake(value)*: Python changed them.
export function usePartsEdit({ value, seq, rpc, onTake }) {
  const [now, setNow] = useState(value);
  const [back, setBack] = useState([]);                  // the parts as they were, for Undo
  const cur = useRef(value), sent = useRef(value), timer = useRef(0), seen = useRef(seq), past = useRef(back);
  const keep = (list) => { past.current = list; setBack(list); };
  const show = (next) => { cur.current = next; setNow(next); };
  const flush = async () => {
    clearTimeout(timer.current); timer.current = 0;
    if (sent.current === cur.current) return;
    keep([...past.current.slice(-49), sent.current]);
    sent.current = cur.current;
    await call(rpc, cur.current);
  };
  const edit = (next) => {
    show(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, SEND);
  };
  const undo = async () => {
    await flush();
    const list = past.current;
    if (!list.length) return;
    show(sent.current = list[list.length - 1]);
    keep(list.slice(0, -1));
    await call(rpc, cur.current);
  };
  useEffect(() => {
    if (seq === seen.current) return;
    if (seen.current) keep([...past.current.slice(-49), sent.current]);
    seen.current = seq;
    show(sent.current = value);
    onTake(value);
  }, [seq]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return { now, cur, edit, flush, undo, canUndo: !!back.length || now !== sent.current };
}
