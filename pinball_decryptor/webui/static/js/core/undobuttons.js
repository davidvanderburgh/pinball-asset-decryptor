// PAD-453 (Video), PAD-2618 (Images, Text, Audio): a tab's Undo and Redo buttons with their keys.  s.undo is undo_steps.py's
// {undo, redo}: what the next one would take back or do again, "" for nothing.
import { html, useEffect, useRef, Button } from "./ui.js";
import { call } from "./rpc.js";

// Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z: false an undo, true a redo, null neither (or a text box has the focus, which keeps an
// undo of its own)
export function undoKeyOf(e) {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || e.defaultPrevented) return null;
  const k = (e.key || "").toLowerCase();
  const redo = k === "y" || (k === "z" && e.shiftKey);
  if (k !== "z" && !redo) return null;
  const el = e.target;
  if (el && (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT"
      || (el.tagName === "INPUT" && !/^(range|checkbox|radio|button)$/.test(el.type)))) return null;
  return redo;
}

// ns: the tab. none / noneRedo: what the buttons say with nothing to undo or redo. cls: the buttons' class prefix.
export function UndoButtons({ ns, s, disabled, none, noneRedo = "Nothing to redo.", cls }) {
  const undo = s.undo || {};
  const at = useRef(null);
  // anywhere on the tab; the Colors bar undoes its profile's changes, and a dialog or another tab is left alone
  useEffect(() => {
    const onKey = (e) => {
      const redo = undoKeyOf(e);
      if (redo == null || (e.target && e.target.closest && e.target.closest(".cpd, .toolwin"))) return;
      const page = at.current && at.current.closest(".page");
      if (!page || !page.getClientRects().length || document.querySelector(".scrim")) return;
      e.preventDefault();
      call(ns + ".undo", redo);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ns]);
  return html`<span class="undo-pair" ref=${at}>
    <${Button} kind="ghost" icon="undo" cls=${cls + "-undo"} disabled=${!undo.undo || disabled} onClick=${() => call(ns + ".undo")}
      title=${{ head: "Undo", lines: [["Ctrl+Z", undo.undo ? "Undo " + undo.undo : none]] }}>Undo<//>
    <${Button} kind="ghost" icon="redo" cls=${cls + "-redo"} disabled=${!undo.redo || disabled} onClick=${() => call(ns + ".undo", true)}
      title=${{ head: "Redo", lines: [["Ctrl+Y", undo.redo ? "Redo " + undo.redo : noneRedo], ["Ctrl+Shift+Z", "Redo as well"]] }}>Redo<//>
  </span>`;
}
