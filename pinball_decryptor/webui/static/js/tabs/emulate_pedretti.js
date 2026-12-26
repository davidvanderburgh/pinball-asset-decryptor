// Emulate (Pedretti Gaming): run Tales of the Arabian Nights on this PC from its
// update zip.  Python half: webui/tabs/emulate_pedretti.py.  The page is the
// Chicago Gaming tab's, as the rig is.

import { html } from "../core/ui.js";
import { RigPage } from "./emulate_cgc.js";

export const css = true;

export default function EmulatePedretti() {
  return html`<${RigPage} ns="emulate_pedretti" fileKey="pedretti_emulate_file" fileLabel="Update (.zip)"
    placeholder="update.zip" cacheTitle="Cache — Pedretti Gaming emulator" />`;
}
