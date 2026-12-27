// Emulate (Pinball 2000): run Revenge From Mars or Star Wars Episode I on this PC
// from the dumps of the machine's chips.  Python half:
// webui/tabs/emulate_pinball2000.py.  The page is the Chicago Gaming tab's.

import { html } from "../core/ui.js";
import { RigPage } from "./emulate_cgc.js";

export const css = true;

export default function EmulatePinball2000() {
  return html`<${RigPage} ns="emulate_pinball2000" fileKey="pinball2000_emulate_file" fileLabel="Machine's chips (.zip)"
    placeholder="chips.zip" cacheTitle="Cache — Pinball 2000 emulator" />`;
}
