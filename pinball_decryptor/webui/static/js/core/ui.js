// Shared components.  Every tab builds from these so the whole app looks
// like one design (docs/plans/web_ui.md, "Writing a tab").
//
//   import { html, Button, Field, PathField, Check, Seg, Select, Card, Chip,
//            Note, Table, Icon, Empty, Modal, openMenu, InfoBadge } from "../core/ui.js";

import { h, html, render, useEffect, useLayoutEffect, useMemo, useRef, useState, useCallback }
  from "../vendor/preact-htm.js";
import { call, setField, holdUnsent, dropUnsent } from "./rpc.js";
import { byHand, rowSlider } from "./rowslide.js";
import { arrivals, shiftOf } from "./arrivals.js";
import { freshSeq, MARK_MS, scrollFor, scrollWay, whenLanded } from "./undomark.js";
import { revealsRows } from "./agentmark.js";
import { dropLeavingMenus, enterPage, leaveMenu, pictureOf, worked } from "./motion.js";
import { useDockWindow } from "./dock.js";
import { fileHeld, filesOver, flyTo, holdFile, letGo, useLanding } from "./dropmotion.js";

export { Roll } from "./roll.js";
export { h, html, render, useEffect, useLayoutEffect, useMemo, useRef, useState, useCallback, useLanding };

export const cx = (...parts) => parts.filter(Boolean).join(" ");
// PAD-2280: a row whose file the running Extract has still to write
export const WAITING_TIP = "Not extracted yet. You can already pick a replacement. Play extracts it next.";

// ---------------------------------------------------------------- icons
const P = {
  extract: "M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3M12 4v11M8 11l4 4 4-4",
  audio: "M3 10v4h4l5 4V6L7 10zM16 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12",
  video: "M3 7a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM16 10l5-3v10l-5-3z",
  images: "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM9 8a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM21 16l-5-5-9 9",
  text: "M5 6h14M12 6v13M8 19h8",
  modes: "M12 3l2.5 5.5L20 9l-4 4 1 6-5-3-5 3 1-6-4-4 5.5-.5z",
  defaults: "M4 7h10M4 12h16M4 17h7M17 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM14 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z",
  write: "M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM9 3v4h6V3M8 14h8M8 17h5",
  multiboot: "M4.5 4h15A1.5 1.5 0 0 1 21 5.5v3A1.5 1.5 0 0 1 19.5 10h-15A1.5 1.5 0 0 1 3 8.5v-3A1.5 1.5 0 0 1 4.5 4zM4.5 14h15a1.5 1.5 0 0 1 1.5 1.5v3a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5v-3A1.5 1.5 0 0 1 4.5 14zM7 7h.01M7 17h.01",
  modpack: "M21 8l-9-5-9 5v8l9 5 9-5zM3 8l9 5 9-5M12 13v8",
  partitions: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 3v9l6.5 5",
  compare: "M4.5 4h4A1.5 1.5 0 0 1 10 5.5v13A1.5 1.5 0 0 1 8.5 20h-4A1.5 1.5 0 0 1 3 18.5v-13A1.5 1.5 0 0 1 4.5 4zM15.5 4h4A1.5 1.5 0 0 1 21 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-4a1.5 1.5 0 0 1-1.5-1.5v-13A1.5 1.5 0 0 1 15.5 4zM10 12h4",
  emulate: "M6 4l14 8-14 8z",
  play: "M6 4l14 8-14 8z",
  // PAD-802: the Visual Pinball tab, a playfield with its flippers and a ball
  playfield: "M7 2h10l2 20H5zM8.5 17.5l2.5 1.5M15.5 17.5l-2.5 1.5M12 8a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2z",
  pause: "M7 5h3v14H7zM14 5h3v14h-3z",
  step: "M5 4l10 8-10 8zM17 5h3v14h-3z",
  // PAD-701: the Audio players' previous / next row
  prev: "M18 5L9 12l9 7zM6 5v14",
  next: "M6 5l9 7-9 7zM18 5v14",
  // PAD-446: a slot's random clips
  clock: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7v5l3 2",
  // PAD-1741: a replacement cut to the original's length
  scissors: "M6 3a3 3 0 1 0 0 6a3 3 0 1 0 0-6M6 15a3 3 0 1 0 0 6a3 3 0 1 0 0-6M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12",
  // PAD-2601: a machine's smart plug
  power: "M12 3v9M7.05 6.05a8 8 0 1 0 9.9 0",
  shuffle: "M3 7h3c3.5 0 4.5 2.5 6 5s2.5 5 6 5h3M3 17h3c1.6 0 2.6-.6 3.4-1.6M14.6 8.6C15.4 7.6 16.4 7 18 7h3M18 4l3 3-3 3M18 14l3 3-3 3",
  stop: "M7 6h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1z",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-3.5-3.5",
  folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  // PAD-754: the animal shelter donations chip and window
  paw: "M6.5 10.5a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6zM12 7.6a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6zM17.5 10.5a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6zM12 11.5c-2.7 0-4.1 2-5.1 3.5-.9 1.3-1.9 2-1.9 3.4A2.8 2.8 0 0 0 7.8 21c1.4 0 2.8-.9 4.2-.9s2.8.9 4.2.9a2.8 2.8 0 0 0 2.8-2.6c0-1.4-1-2.1-1.9-3.4-1-1.5-2.4-3.5-5.1-3.5z",
  // Discord's own logo (Simple Icons, the one pad-triage's thread button
  // uses): a filled shape, which .sx-discord-btn fills (PAD-815)
  discord: "M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.74 19.74 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 0 0-.041-.106 13.1 13.1 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.094.252-.192.372-.291a.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.009c.12.1.246.198.373.292a.077.077 0 0 1-.006.127 12.3 12.3 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.84 19.84 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z",
  file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5",
  info: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v5M12 8h.01",
  scales: "M12 4v16M8 20h8M5 7h14M5 7l-3 7h6zM19 7l-3 7h6z",      // PAD-2665: Balance
  warn: "M12 3l10 18H2zM12 10v4M12 18h.01",
  error: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9 9l6 6M15 9l-6 6",
  question: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01",
  check: "M5 12l5 5L20 7",
  ban: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM5.6 5.6l12.8 12.8",
  x: "M6 6l12 12M18 6L6 18",
  down: "M6 9l6 6 6-6",
  up: "M6 15l6-6 6 6",
  sort: "M8 5v14M4 15l4 4 4-4M16 19V5M12 9l4-4 4 4",
  right: "M9 6l6 6-6 6",
  left: "M15 6l-6 6 6 6",
  edit: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  expand: "M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5",
  shrink: "M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5",
  refresh: "M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7",
  help: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01",
  gear: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  // PAD-515: a line the game paints as it plays
  brush: "M19.2 3.4a1.9 1.9 0 0 1 2.7 2.7L12.6 15.4 10 12.8zM8.6 14.2c-2 0-3.6 1.6-3.6 3.6 0 1.3-.9 2.1-2.4 2.5 1.4.9 2.8 1.3 4.4 1.3 2.6 0 4.4-1.9 4.4-4.4z",
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  // PAD-458: the top bar's language button
  // Simon (2026-12-01): the Play options pages' own icons (Mockups/play-options-subtabs.html)
  handicap: "M5 20V10M12 20V4M19 20v-7M3 10h4M10 4h4M17 13h4",
  coop: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM3 21v-1a6 6 0 0 1 12 0v1M16 3.1a4 4 0 0 1 0 7.8M21 21v-1a6 6 0 0 0-4-5.6",
  online: "M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3.6 9h16.8M3.6 15h16.8M12 3c2.4 2.5 3.6 5.5 3.6 9s-1.2 6.5-3.6 9c-2.4-2.5-3.6-5.5-3.6-9S9.6 5.5 12 3z",
  log: "M4 6h16M4 10h16M4 14h10M4 18h7",
  external: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
  copy: "M9 9h10v10H9zM5 15V5h10",
  grip: "M9 6h.01M9 12h.01M9 18h.01M15 6h.01M15 12h.01M15 18h.01",
  zoomin: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-3.5-3.5M11 8v6M8 11h6",
  zoomout: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-3.5-3.5M8 11h6",
  fit: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  // PAD-1191: leave a video's full screen (the corners turned in)
  unfit: "M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5",
  sd: "M7 3h7l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM10 3v4M13 3v4",
  disk: "M4 5h16v14H4zM4 15h16M8 18h.01",
  upload: "M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3",
  usb: "M8 10h8v10a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1zM10 10V3h4v7M11.8 6.5h.4",
  download: "M12 4v12M7 11l5 5 5-5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3",
  print: "M7 9V3h10v6M7 17H4a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-3M7 14h10v7H7z",
  undo: "M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3",
  redo: "M15 14l5-5-5-5M20 9H9a5 5 0 0 0 0 10h3",
  lock: "M6 11h12v9H6zM8 11V7a4 4 0 0 1 8 0v4",
  key: "M8 11a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM11 12.5l8.5-8.5M16.5 7l2.5 2.5M14 9.5l2 2",
  // PAD-451: a line of text corrected through its font's pictures
  link: "M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7.1-7.1l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7.1 7.1l1.7-1.7",
  // PAD-448: a game's own clip unlocked by Advanced
  unlock: "M6 11h12v9H6zM8 11V7a4 4 0 0 1 7.7-1.5",
  star: "M12 3l2.5 5.5L20 9l-4 4 1 6-5-3-5 3 1-6-4-4 5.5-.5z",
  bulb: "M9 18h6M10 21h4M12 3a6 6 0 0 0-3.7 10.7c.8.7 1.2 1.4 1.2 2.3h5c0-.9.4-1.6 1.2-2.3A6 6 0 0 0 12 3z",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
  moon: "M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z",
  blocks: "M4 4h6v2.5a1.5 1.5 0 0 0 3 0V4h7v7h-2.5a1.5 1.5 0 0 0 0 3H20v6H4v-6h2.5a1.5 1.5 0 0 0 0-3H4z",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7",
  wave: "M2 12h2l2-6 3 12 3-9 2 6 2-3h6",
  music: "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  image: "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15.5 8.5h.01",
  film: "M4 4h16v16H4zM8 4v16M16 4v16M4 8h4M4 12h4M4 16h4M16 8h4M16 12h4M16 16h4",
  save: "M5 3h11l3 3v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM7 3v5h8V3M7 21v-7h10v7",
  // PAD-2287: the Showcase, a cover in front of two more
  shelf: "M4 11h16v10H4zM6 7h12M8 3h8",
  flag: "M5 21V4M5 4h12l-2 4 2 4H5",
  // PAD-370: the board and its paint dots apart, so a colored palette can be filled in
  palette: ["M12 3a9 9 0 0 0 0 18c1.1 0 1.8-.8 1.8-1.8 0-.5-.2-.9-.5-1.2-.3-.3-.5-.7-.5-1.2 0-1 .8-1.8 1.8-1.8H17a4 4 0 0 0 4-4c0-4.4-4-8-9-8z",
    "M7.5 11.5h.01M10 7.5h.01M14.5 7.5h.01M17 11h.01"],
  // PAD-2541: the gear menu's rows
  contrast: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 3v18M15 4.6v14.8M18 6.4v11.2",
  monitor: "M5 4h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM12 17v3M8 20h8",
  robot: "M7 8h10a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2zM12 8V4.5M12 4h.01M9.5 12.5v1.5M14.5 12.5v1.5M2.5 12.5v3M21.5 12.5v3",
  wrench: "M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9z",
  bell: "M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 21h4",
  // PAD-1040: the cabinet's two blades, lit
  lights: "M7 3v18M17 3v18M3 6l2 1.5M3 18l2-1.5M21 6l-2 1.5M21 18l-2-1.5M12 9v6",
  scenes: "M12 3l9 4.5-9 4.5-9-4.5zM3 12l9 4.5 9-4.5M3 16.5L12 21l9-4.5",
  more: "M5 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2zM12 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2zM19 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2z",
  // PAD-1549: a place on the playfield (the ring map)
  map: "M12 21s-6.5-5.6-6.5-11.2a6.5 6.5 0 0 1 13 0C18.5 15.4 12 21 12 21zM12 7.3a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
  medal: "M12 14.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11zM8.4 13.2 6.8 21l5.2-2.6 5.2 2.6-1.6-7.8M12 6.8v4.4",      // PAD-2718
  tv: "M3 5h18v12H3zM8.5 20.5h7M12 17v3.5",       // PAD-2608
  pad: "M3 7h18v10H3zM7 12h.01M10.5 12h.01M13.5 12h.01M17 12h.01",       // PAD-2513: a door's row of buttons
  trophy: "M7 4h10v5a5 5 0 0 1-10 0zM7 5.5H4V7a3 3 0 0 0 3 3M17 5.5h3V7a3 3 0 0 1-3 3M12 14v3.5M8.5 20h7M9.5 20l.6-2.5h3.8l.6 2.5",
  chat: "M4 5h16v11h-8.5L7 20v-4H4zM8 9.5h8M8 12.5h5",
  phone: "M8 2.5h8a1.5 1.5 0 0 1 1.5 1.5v16a1.5 1.5 0 0 1-1.5 1.5H8A1.5 1.5 0 0 1 6.5 20V4A1.5 1.5 0 0 1 8 2.5zM10.5 18.5h3",
  eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  "eye-off": "M3 3l18 18M10.6 5.1A9.8 9.8 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7a9.6 9.6 0 0 0 4.4-1.1M9.9 9.9a3 3 0 0 0 4.2 4.2",
};

export function Icon({ name, cls = "", title }) {
  const d = P[name] || P.info;
  // two paths (palette): an outline that can be filled (.i-body) and the marks on it (.i-dots)
  const paths = Array.isArray(d) ? html`<path class="i-body" d=${d[0]} /><path class="i-dots" d=${d[1]} />` : html`<path d=${d} />`;
  return html`<svg class=${cx("i", cls)} viewBox="0 0 24 24" aria-hidden=${title ? "false" : "true"}>${title ? html`<title>${title}</title>` : null}${paths}</svg>`;
}

// The arrow of something that folds: it turns from right to down (PAD-2299).
export const Twist = ({ open }) => html`<${Icon} name="right" cls=${open ? "twist open" : "twist"} />`;

// --------------------------------------------------------------- tooltip
// Every tooltip in the app shows the moment the pointer is over its element
// and follows the pointer.  tip(text) marks an element with data-tip; a plain
// title="" is taken over the same way (lifted off while hovered, so the
// browser's own slow, fixed tooltip never shows, and put back on leave).
// One delegated handler serves both; keyboard focus shows the tip under the
// element instead, since there is no pointer to follow.
let tipEl = null;
let tipSrc = null;       // the element whose tip is current (shown, or dismissed by a click)
let tipLifted = null;    // {el, text}: a title="" held off its element while hovered
let tipShown = false;
let tipFollow = false;   // shown for the pointer (follows it), not for keyboard focus
function tipBox(text, rich) {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "tip";
    document.body.appendChild(tipEl);
  }
  tipEl.textContent = "";
  let spec = null;
  try { spec = rich ? JSON.parse(rich) : null; } catch (e) { spec = null; }
  // PAD-942: tip({image, w, h}) shows a picture under the words (a table's
  // playfield); its size is on the element, so the box is laid out before it loads
  tipEl.className = "tip" + (spec && spec.image ? " tip-pic" : "");
  if (spec) {
    // a heading, then one line each; a [key, what] line puts the key in its own column
    const add = (cls, txt) => {
      const d = document.createElement("div");
      d.className = cls;
      if (txt != null) d.textContent = txt;
      tipEl.appendChild(d);
      return d;
    };
    if (spec.head) add("tip-h", spec.head);
    for (const ln of spec.lines || []) {
      if (ln == null || ln === "") continue;
      // PAD-1005: {sec} a section's own small heading, {li} a bulleted line, {bar: [{v, label,
      // kind}], of} a bar of parts against a whole (the machine's memory: what each part takes)
      if (ln && typeof ln === "object" && ln.sec != null) { add("tip-sec", ln.sec); continue; }
      if (ln && typeof ln === "object" && ln.li != null) { add("tip-li", ln.li); continue; }
      if (ln && typeof ln === "object" && Array.isArray(ln.bar)) {
        const bar = add("tip-bar");
        const whole = Math.max(ln.of || 0, ln.bar.reduce((t, p) => t + (p.v || 0), 0)) || 1;
        for (const p of ln.bar) {
          const seg = document.createElement("span");
          seg.className = "tip-seg " + (p.kind || "");
          seg.style.width = (100 * (p.v || 0) / whole).toFixed(2) + "%";
          bar.appendChild(seg);
        }
        if (ln.of && ln.of < whole) {                       // the limit, inside an overfull bar
          const mark = document.createElement("span");
          mark.className = "tip-cap";
          mark.style.left = (100 * ln.of / whole).toFixed(2) + "%";
          bar.appendChild(mark);
        }
        const key = add("tip-keys");
        for (const p of ln.bar) {
          if (!p.label) continue;
          const k = document.createElement("span");
          const sw = document.createElement("i");
          sw.className = "tip-seg " + (p.kind || "");
          k.append(sw, p.label);
          key.appendChild(k);
        }
        continue;
      }
      // Simon (2026-11-19): {text, tone} a line in a colour of its own ("accent" orange, "info" blue) - the Images
      // tab's replacement name says what its own colour means, in that colour
      if (ln && typeof ln === "object" && ln.text != null) { add("tip-l tip-tone-" + (ln.tone || "ink"), ln.text); continue; }
      // PAD-2310: {dot, say} a line that starts with the coloured dot it is about ("err" red, "warn" amber)
      if (typeof ln === "object" && ln.dot) {
        const row = add("tip-row");
        const d = document.createElement("span");
        d.className = "tip-dot " + ln.dot;
        const v = document.createElement("span");
        v.textContent = ln.say;
        row.append(d, v);
        continue;
      }
      if (typeof ln === "object" && !Array.isArray(ln)) {
        // PAD-369 (DragonRR): a file's color profile, in one color of its own in every tooltip
        const row = add("tip-l tip-cp");
        const v = document.createElement("b");
        v.textContent = ln.profile;
        row.append("Color profile: ", v);
        continue;
      }
      if (!Array.isArray(ln)) { add("tip-l", ln); continue; }
      const row = add("tip-row");
      const k = document.createElement("span");
      k.className = "tip-k";
      k.textContent = ln[0];
      const v = document.createElement("span");
      v.textContent = ln[1];
      row.append(k, v);
    }
    if (spec.image) {
      const img = document.createElement("img");
      img.className = "tip-img";
      img.alt = "";
      if (spec.w && spec.h) { img.width = spec.w; img.height = spec.h; }
      img.src = spec.image;
      tipEl.appendChild(img);
    }
  } else {
    tipEl.textContent = text;
  }
  tipEl.style.display = "block";
  tipShown = true;
}
function placeTip(x, y) {
  tipEl.style.left = x + "px";
  tipEl.style.top = y + "px";
}
// Beside the pointer (client px), flipped to the other side at a window edge.
function tipAtPointer(cx, cy) {
  const z = pageZoom();
  const px = cx / z, py = cy / z;
  const tw = tipEl.offsetWidth, th = tipEl.offsetHeight;
  const vw = window.innerWidth / z, vh = window.innerHeight / z;
  let x = px + 12, y = py + 20;
  if (x + tw > vw - 8) x = Math.max(8, px - tw - 12);
  if (y + th > vh - 8) y = Math.max(8, py - th - 10);
  placeTip(x, y);
}
function tipUnder(target) {
  const z = pageZoom();
  const rr = target.getBoundingClientRect();
  const r = { left: rr.left / z, top: rr.top / z, bottom: rr.bottom / z };
  const tw = tipEl.offsetWidth, th = tipEl.offsetHeight;
  const vw = window.innerWidth / z, vh = window.innerHeight / z;
  let y = r.bottom + 6;
  if (y + th > vh - 8) y = r.top - th - 6;
  placeTip(Math.min(vw - tw - 8, Math.max(8, r.left)), y);
}
function hideTip() { tipShown = false; if (tipEl) tipEl.style.display = "none"; }
function restoreTitle() {
  if (tipLifted) {
    const { el, text } = tipLifted;
    if (!el.hasAttribute("title")) el.setAttribute("title", text);
    tipLifted = null;
  }
}
function dropTip() { hideTip(); restoreTitle(); tipSrc = null; }
// The nearest element (from the one under the pointer up) with a tooltip.
function tipSource(node) {
  for (let el = node; el && el.nodeType === 1; el = el.parentElement) {
    if (el === tipLifted?.el) return el;
    const t = el.getAttribute("title");
    if (t || el.hasAttribute("data-tip")) return el;
  }
  return null;
}
// PAD-2230: an element with data-tip-open (the left menu's items) shows that
// text instead while the menu is open, since its label is already in view;
// empty = no tooltip.  The full data-tip shows when the menu is folded to icons.
function railOpen() { return !document.documentElement.classList.contains("w-rail"); }
function tipText(el) {
  if (el === tipLifted?.el && !el.hasAttribute("title")) return tipLifted.text;
  if (el.hasAttribute("data-tip-open") && railOpen()) return el.getAttribute("data-tip-open");
  return el.getAttribute("title") || el.getAttribute("data-tip") || "";
}
document.addEventListener("mouseover", (e) => {
  const src = tipSource(e.target);
  if (src === tipSrc) return;               // still inside the same tooltip's element
  dropTip();
  if (!src) return;
  const text = tipText(src);
  if (!text) return;
  const open = src.hasAttribute("data-tip-open") && railOpen();
  if (src.hasAttribute("title")) {          // keep the browser's own tooltip away
    tipLifted = { el: src, text: src.getAttribute("title") };
    src.removeAttribute("title");
  }
  tipSrc = src;
  tipBox(text, open ? null : src.getAttribute("data-tip-rich"));
  tipFollow = true;
  tipAtPointer(e.clientX, e.clientY);
}, true);
document.addEventListener("mousemove", (e) => {
  if (tipShown && tipFollow) tipAtPointer(e.clientX, e.clientY);
}, true);
document.addEventListener("mouseout", (e) => { if (!e.relatedTarget) dropTip(); }, true);
// A click, a key or a scroll puts the tip away until the pointer moves to
// another element (tipSrc stays, so the same element does not bring it back).
for (const ev of ["pointerdown", "keydown", "wheel"]) window.addEventListener(ev, () => hideTip(), true);
window.addEventListener("blur", dropTip);
setInterval(() => { if (tipSrc && !tipSrc.isConnected) dropTip(); }, 500);
// The page's zoom (CSS zoom on <html>): rectangles are measured in screen
// pixels, styles are laid out in page pixels.
export function pageZoom() { return Number(document.documentElement.style.zoom) || 1; }
// Long help text: <span ...${tip("text")}> shows it on hover.  tip({head, lines}) lays it out:
// a bold heading, then a line each; a line given as [key, what] shows the key (a click or a
// shortcut) in its own column.
// tip(text, {open}): *open* is the text to show instead while the left menu is
// open ("" = none), for a menu item whose label already says *text*.
export function tip(text, opts) {
  if (!text) return {};
  const openText = opts && opts.open != null ? String(opts.open) : null;
  let rich = null;
  if (typeof text === "object") {
    rich = JSON.stringify(text);
    text = [text.head, ...(text.lines || []).map((l) => (Array.isArray(l) ? l.join(": ")
      : l && typeof l === "object" ? (l.sec != null ? l.sec : l.li != null ? "• " + l.li : l.dot ? l.say
        : Array.isArray(l.bar) ? l.bar.map((p) => p.label).filter(Boolean).join(", ")
        : "Color profile: " + l.profile) : l))]
      .filter(Boolean).join("\n");
  }
  return {
    "data-tip": text,
    ...(rich ? { "data-tip-rich": rich } : {}),
    ...(openText != null ? { "data-tip-open": openText } : {}),
    onFocus: (e) => {
      if (!e.currentTarget.matches(":focus-visible")) return;   // a click's focus, not the keyboard's
      const open = openText != null && railOpen();
      if (open && !openText) return;
      tipBox(open ? openText : text, open ? null : rich);
      tipFollow = false;
      tipUnder(e.currentTarget);
    },
    onBlur: () => { if (!tipFollow) hideTip(); },
  };
}

// A round "i": hover shows the text; with onClick it opens a window too.
export function InfoBadge({ text, label = "i", onClick }) {
  return html`<button type="button" class="badge-i" aria-label=${text} onClick=${onClick}
    style=${onClick ? "cursor:pointer" : undefined} ...${tip(text)}>${label}</button>`;
}

// --------------------------------------------------------------- controls
// drop: it opens a file / folder picker, so files from the desktop dropped on
// it answer that picker (see armDrop below, PAD-838).
// PAD-2294: a button can show its work, label to spinner to a tick that draws itself. The tick is only for work known to
// have succeeded (motion.js worked()); anything else just brings the label back, and the page says what happened.
//   work: onClick returns the promise of its call, and the call's answer says how it went.
//   busy + done: the page's state says when the work runs (busy), and done is whether the last run succeeded.
const TICK_MS = 900, SPIN_AFTER_MS = 120;       // an answer quicker than that needs no spinner
function useWork(ref, onClick, work, busy, done) {
  const [phase, setPhase] = useState("");       // "" the label, "work" the spinner, "done" the tick
  const at = useRef({ busy: !!busy, running: false, timer: 0, wide: 0 }).current;
  const show = (p) => {
    clearTimeout(at.timer);
    setPhase(p);
    if (p === "done") at.timer = setTimeout(() => setPhase(""), TICK_MS);
  };
  useEffect(() => () => { clearTimeout(at.timer); at.gone = true; }, []);
  useLayoutEffect(() => {
    const ended = at.busy && !busy;
    at.busy = !!busy;
    if (ended && done) show("done"); else if (busy && phase) show("");
  }, [!!busy]);
  const click = (e) => {
    if (at.running) return undefined;
    if (work || done !== undefined) at.wide = ref.current ? ref.current.offsetWidth : 0;     // it keeps its size meanwhile
    if (phase) show("");
    const r = onClick && onClick(e);
    if (!work || !r || typeof r.then !== "function") return r;
    at.running = true;
    clearTimeout(at.timer);
    at.timer = setTimeout(() => setPhase("work"), SPIN_AFTER_MS);
    const end = (ok) => { at.running = false; if (!at.gone) show(ok ? "done" : ""); };
    r.then((a) => end(worked(a)), () => end(false));
    return r;
  };
  return [phase, onClick ? click : onClick, (phase || busy) && at.wide ? { minWidth: at.wide + "px" } : undefined];
}

export function Button({ kind = "", size = "", icon, iconRight, onClick, disabled, title,
                         children, busy, done, work, type = "button", cls = "", label, autoFocus, drop, guide }) {
  const ref = useRef(null);
  useEffect(() => { if (autoFocus && ref.current) ref.current.focus(); }, []);
  const [phase, click, style] = useWork(ref, onClick, work, busy, done);
  return html`<button type=${type} ref=${ref} class=${cx("btn", kind, size, !children && icon && "icon", cls, phase && "fx")}
    data-drop=${drop ? "" : undefined} data-guide=${guide} style=${style} aria-busy=${phase === "work" ? "true" : undefined}
    disabled=${!!disabled} onClick=${click} aria-label=${label || (typeof title === "string" && !children ? title : undefined)}
    ...${tip(title)}>
    ${busy ? html`<span class="spin"></span>` : icon ? (typeof icon === "string" ? html`<${Icon} name=${icon} />` : icon) : null}
    ${children}
    ${iconRight ? html`<${Icon} name=${iconRight} />` : null}
    ${phase ? html`<span class="btn-fx" aria-hidden="true">${phase === "work" ? html`<span class="spin"></span>`
      : html`<svg class="btn-tick" viewBox="0 0 24 24"><path pathLength="1" d="M5 12.5l4.5 4.5L19 7.5" /></svg>`}</span>` : null}
  </button>`;
}

// A text input that keeps its own value while focused and follows the
// store otherwise.  With ns+k it sends edits to Python (ui.set, debounced);
// with onChange it just reports them.  onCommit fires on Enter / blur.
export function Field({ ns, k, value, onChange, onCommit, placeholder, mono, sm, readOnly,
                        type = "text", cls = "", id, disabled, prefix, suffix, list,
                        width, delay = 250, title, autoFocus, bad, inputCls = "",
                        maxLength, min, max, step, selectAll }) {
  const [local, setLocal] = useState(value ?? "");
  const focused = useRef(false);
  const ref = useRef(null);
  useEffect(() => { if (!focused.current) setLocal(value ?? ""); }, [value]);
  useEffect(() => {
    if (autoFocus && ref.current) { ref.current.focus(); if (selectAll) ref.current.select(); }
  }, []);
  const send = (v, flush) => {
    if (onChange) { onChange(v); return Promise.resolve(true); }
    if (ns && k) return setField(ns, k, v, { delay, flush });
    return Promise.resolve(true);
  };
  // the edit reaches Python BEFORE onCommit's call, so the two never race
  const commit = async (v) => {
    await send(v, true);
    if (onCommit) onCommit(v);
  };
  return html`<div data-ak=${ns && k || undefined} class=${cx("field", mono && "mono", sm && "sm", readOnly && "ro", disabled && "disabled", bad && "bad", cls)}
      style=${width ? `width:${typeof width === "number" ? width + "px" : width}` : undefined} ...${tip(title)}>
    ${prefix}
    <input id=${id} ref=${ref} type=${type} class=${inputCls} value=${local} placeholder=${placeholder} readOnly=${!!readOnly}
      disabled=${!!disabled} list=${list} spellcheck="false" maxLength=${maxLength} min=${min} max=${max} step=${step}
      onFocus=${() => { focused.current = true; }}
      onBlur=${(e) => { focused.current = false; if (!readOnly) commit(e.target.value); }}
      onInput=${(e) => { setLocal(e.target.value); if (!readOnly) send(e.target.value, false); }}
      onKeyDown=${(e) => { if (e.key === "Enter" && !readOnly) commit(e.target.value); }} />
    ${suffix}
  </div>`;
}

// A path with Browse… (and an optional history dropdown of recent paths).
export function PathField({ ns, k, value, onBrowse, browseLabel = "Browse…", placeholder,
                            history, readOnly, disabled, onCommit, title, extra, bad, guide }) {
  const listId = history && history.length ? `hist-${ns}-${k}` : undefined;
  // a file dropped on the path or its Browse… answers Browse…'s picker (PAD-838)
  return html`<div class="row" style="gap:8px" data-guide=${guide} data-drop=${onBrowse && !disabled ? "" : undefined}>
    <${Field} ns=${ns} k=${k} value=${value} mono readOnly=${readOnly} disabled=${disabled}
      placeholder=${placeholder} cls="grow" list=${listId} onCommit=${onCommit} title=${title} bad=${bad} />
    ${listId ? html`<datalist id=${listId}>${history.map((p) => html`<option value=${p} />`)}</datalist>` : null}
    ${onBrowse ? html`<${Button} onClick=${onBrowse} disabled=${disabled} drop>${browseLabel}<//>` : null}
    ${extra}
  </div>`;
}

export function Select({ value, options, onChange, ns, k, sm, disabled, width, cls = "", title, label, id }) {
  const opts = (options || []).map((o) => (typeof o === "object" ? o : { value: o, label: String(o) }));
  const change = (e) => {
    const v = e.target.value;
    if (onChange) onChange(v);
    else if (ns && k) setField(ns, k, v, { flush: true });
  };
  const one = (o) => html`<option value=${o.value} disabled=${o.disabled}>${o.label}</option>`;
  // an option with a `group` goes under that heading (an <optgroup>), with the ones next to it in the same group
  const runs = [];
  for (const o of opts) {
    const last = runs[runs.length - 1];
    if (last && o.group && last.group === o.group) last.items.push(o);
    else runs.push({ group: o.group, items: [o] });
  }
  return html`<div data-ak=${ns && k || undefined} class=${cx("field", sm && "sm", disabled && "disabled", cls)}
      style=${width ? `width:${typeof width === "number" ? width + "px" : width}` : undefined} ...${tip(title)}>
    <select id=${id} aria-label=${label} value=${value ?? ""} onChange=${change} disabled=${!!disabled}>
      ${runs.map((r) => (r.group ? html`<optgroup label=${r.group}>${r.items.map(one)}</optgroup>` : r.items.map(one)))}
    </select>
    <span class="caret">▾</span>
  </div>`;
}

export function Seg({ value, options, onChange, ns, k, disabled }) {
  const opts = (options || []).map((o) => (typeof o === "object" ? o : { value: o, label: String(o) }));
  const pick = (v) => {
    if (onChange) onChange(v);
    else if (ns && k) setField(ns, k, v, { flush: true });
  };
  return html`<div class="seg" role="radiogroup" data-ak=${ns && k || undefined}>
    ${opts.map((o) => html`<button type="button" role="radio" aria-checked=${o.value === value}
      class=${o.value === value ? "on" : ""} disabled=${disabled || o.disabled}
      onClick=${() => pick(o.value)} ...${tip(o.title)}>${o.label}</button>`)}
  </div>`;
}

export function Check({ checked, onChange, ns, k, label, disabled, title, wrap, cls = "", children }) {
  const change = (e) => {
    const v = e.target.checked;
    if (onChange) onChange(v);
    else if (ns && k) setField(ns, k, v, { flush: true });
  };
  return html`<label data-ak=${ns && k || undefined} class=${cx("chk", wrap && "wrap-ok", disabled && "disabled", cls)} ...${tip(title)}>
    <input type="checkbox" checked=${!!checked} disabled=${!!disabled} onChange=${change} />
    <span>${label}${children}</span>
  </label>`;
}

// Simon (2026-11-29): "Replace the checkbox with a padlock which is locked or unlocked graphically. Make the padlock
// bold/ clearly representing locked and unlocked (like the check mark does)" and "Change the preview checkboxes to eye
// graphics but make them obvious - just as clear as the nice bold tick". A checkbox drawn as an icon in the tick's own
// box: on = the accent-filled box with the *on* icon in white (as a ticked box), off = an outlined box with the *off*
// icon. The real checkbox stays underneath (keyboard, screen readers), only hidden from view.
export function IconCheck({ checked, onChange, label, disabled, title, on, off, cls = "", aria }) {
  return html`<label class=${cx("chk icheck", checked && "is-on", disabled && "disabled", cls)} ...${tip(title)}>
    <input type="checkbox" checked=${!!checked} disabled=${!!disabled} aria-label=${aria || label}
      onChange=${(e) => onChange && onChange(e.target.checked)} />
    <span class="icheck-box" aria-hidden="true"><${Icon} name=${checked ? on : off} /></span>
    ${label ? html`<span>${label}</span>` : null}
  </label>`;
}

export function Radio({ checked, onChange, name, label, disabled, title, value }) {
  return html`<label class=${cx("chk", disabled && "disabled")} ...${tip(title)}>
    <input type="radio" name=${name} value=${value} checked=${!!checked} disabled=${!!disabled}
      onChange=${(e) => e.target.checked && onChange && onChange(value)} />
    <span>${label}</span>
  </label>`;
}

export function Chip({ kind = "", dot, children, title, sm, onClick }) {
  if (onClick) {
    return html`<button type="button" class=${cx("chip", kind, sm && "sm")} style="cursor:pointer;background:none" onClick=${onClick} ...${tip(title)}>${dot ? html`<span class="dot"></span>` : null}${children}</button>`;
  }
  return html`<span class=${cx("chip", kind, sm && "sm")} ...${tip(title)}>${dot ? html`<span class="dot"></span>` : null}${children}</span>`;
}

export function Card({ title, sub, extra, children, footer, cls = "", bodyCls = "", style, bodyStyle, head }) {
  return html`<section class=${cx("card", cls)} style=${style}>
    ${title || extra || head ? html`<div class="hd">${head || html`<span class="h2">${title}</span>${sub ? html`<span class="muted small">${sub}</span>` : null}<span class="sp"></span>${extra}`}</div>` : null}
    <div class=${cx("bd", bodyCls)} style=${bodyStyle}>${children}</div>
    ${footer ? html`<div class="ft">${footer}</div>` : null}
  </section>`;
}

const NOTE_ICON = { warn: "warn", err: "error", ok: "check", info: "info", "": "info" };
export function Note({ kind = "", children, icon, action }) {
  return html`<div class=${cx("note", kind)}><${Icon} name=${icon || NOTE_ICON[kind] || "info"} />
    <div class="body-text">${children}</div>${action}</div>`;
}

export function Empty({ icon = "info", title, children, action }) {
  return html`<div class="empty"><${Icon} name=${icon} cls="xl" />${title ? html`<div class="h2">${title}</div>` : null}
    ${children ? html`<div class="small" style="max-width:520px">${children}</div>` : null}${action}</div>`;
}

export function Progress({ pct, busy }) {
  return html`<div class=${cx("prog", busy && "busy")}><i style=${`width:${busy ? 30 : Math.max(0, Math.min(100, pct || 0))}%`}></i></div>`;
}

export function Spinner() { return html`<span class="spin" role="status" aria-label="Working"></span>`; }

export function PageHead({ title, sub, children }) {
  return html`<div class="pagehead"><div class="grow"><h1 class="h1">${title}</h1>${sub ? html`<p>${sub}</p>` : null}</div>
    ${children ? html`<div class="actions">${children}</div>` : null}</div>`;
}

// ------------------------------------------------- files from the desktop
// PAD-838.  A page never learns where a dropped file lives; the app window's
// own drop handler does, and keeps the paths for "ui.drop_arm", which makes
// the next file / folder picker answer with them instead of showing.  So a
// drop on anything marked data-drop (a Button with drop, a PathField) arms,
// then clicks it: its picker takes the files, through every check a picked
// file gets.  A Table's onFileDrop does the same for a row.
const hasFiles = (e) => !!e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
export async function armDrop(e) {
  const names = [...e.dataTransfer.files].map((f) => f.name);
  filesOver(false);
  if (!names.length) return false;
  holdFile(e.clientX, e.clientY, names[0]);
  let armed = false;
  try { armed = !!(await call("ui.drop_arm", names)); } finally { if (!armed) letGo(); }
  return armed;
}
// A path box answers for the Browse… beside it (PAD-838: the New project
// window's Stock image box took nothing): the nearest row around the box
// that holds exactly one data-drop button is the target.
const fieldRow = (t) => {
  let el = t.closest(".field");
  for (let i = 0; el && i < 3; i++, el = el.parentElement) {
    const btns = el.querySelectorAll("button[data-drop]");
    if (btns.length === 1) return el;
    if (btns.length > 1) return null;
  }
  return null;
};
const dropTarget = (e) => {
  const t = e.target && e.target.closest ? e.target : null;
  if (!t) return null;
  const el = t.closest("[data-drop]") || fieldRow(t);
  if (!el) return null;
  const btn = el.matches("button") ? el : el.querySelector("button[data-drop]");
  return btn && !btn.disabled ? el : null;
};
let dropLit = null;
const lightDrop = (el) => {
  if (dropLit === el) return;
  if (dropLit) dropLit.classList.remove("drop-on");
  dropLit = el;
  if (el) el.classList.add("drop-on");
};
window.addEventListener("dragover", (e) => {
  if (!hasFiles(e) || e.defaultPrevented) { lightDrop(null); return; }
  const el = dropTarget(e);
  lightDrop(el);
  if (el) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; }
});
window.addEventListener("dragleave", (e) => { if (!e.relatedTarget) lightDrop(null); });
window.addEventListener("dragend", () => lightDrop(null));
// PAD-2297: everything that takes a file lifts while one is over the window. A dragleave with nowhere to go to is the
// window's edge, or (WebKit) just the next element: the dragover that follows then keeps things up.
for (const kind of ["dragenter", "dragover"]) window.addEventListener(kind, (e) => { if (hasFiles(e)) filesOver(true); }, true);
window.addEventListener("dragleave", (e) => { if (!e.relatedTarget && hasFiles(e)) filesOver(true, 400); }, true);
// capture: the app window's own drop handler on the document cancels every
// drop before it would bubble here (a row's drop is its own, see Table)
window.addEventListener("drop", async (e) => {
  lightDrop(null);
  filesOver(false);
  if (!hasFiles(e)) return;
  const el = dropTarget(e);
  if (!el) return;
  e.preventDefault();
  const btn = el.matches("button") ? el : el.querySelector("button[data-drop]");
  if (!(await armDrop(e))) return;
  btn.click();
  // a list's Choose… has sent the file to its row by now; anything else takes it in itself
  if (fileHeld()) flyTo(btn.getBoundingClientRect());
}, true);

// ----------------------------------------------------------------- table
// columns: [{key, label, width: "120px" | "minmax(0,1fr)", num, render(row), sort, title}]
// A virtual list: only the rows in view are in the DOM, so 3 000 rows scroll
// smoothly.  rowKey(row) -> stable id; selected: id or Set of ids.
// resizable: drag a header's right edge; widths = {key: px} saved widths;
// onResize(widths) gets every column's px after a drag (Tk saved the dragged
// widths under column_widths).  The last column always takes what is left.
// keepOthers: a drag gives onResize only the dragged column, plus the stretching
// columns before it (held where they are, so the divider stays under the
// pointer); every other column goes on fitting or stretching.
// onFileDrop(row, i): files from the desktop dropped on a row, once armed (see
// armDrop): open the row's picker and they answer it.  The row lights while
// they are over it; fileDropOk(row, i) says which rows take them.
// landing: a useLanding() (dropmotion.js): the dropped file flies to the row's "rep" column and
// the row is swept once its replacement is set.
// waiting(row): its file is still to come (PAD-2280).  The row is swept once when it lands (arrivals.js), and the row at
// the top of the view stays where it is when others come in above it.
// ticker: newest first, and rows come in by themselves (PAD-2722).  "slide": they slide in at the top; "hold": the rows on
// screen stay where they are.  A list scrolled down holds either way.
// agent: the tab this list is of; what an agent changed in it is found by it (agentmark.js, PAD-2671).
// mark: {seq, keys} of the last Undo or Redo (undomark.js): the first of those rows is scrolled into view and all of them flash.
// marked: each row carries its key (data-rk).  flown: the keys of rows that leave the list by their own flight (rowflight.js).
export function Table({ columns, rows, rowKey = (r, i) => i, selected, onSelect, onActivate,
                        rowClass, sort, onSort, empty, rowHeight = 34, cls = "", style,
                        onContext, header = true, multi, resizable, widths, onResize, keepOthers,
                        onFileDrop, fileDropOk, landing, waiting, marked, flown, mark, agent, ticker }) {
  const scroller = useRef(null);
  const headRef = useRef(null);
  const [view, setView] = useState({ top: 0, h: 600 });
  const [live, setLive] = useState(null);
  const [dropOn, setDropOn] = useState(null);     // the row files are dragged over
  if (landing) landing.list.current = { scroller, col: columns.findIndex((c) => c.key === "rep") };
  const wmap = live || widths || null;
  const template = columns.map((c, i) => (i === columns.length - 1 ? (c.width && !/px$/.test(c.width) ? c.width : "minmax(0,1fr)")
    : wmap && wmap[c.key] ? Math.max(36, wmap[c.key]) + "px" : (c.width || "minmax(0,1fr)"))).join(" ");
  const startResize = (e, idx) => {
    e.preventDefault(); e.stopPropagation();
    const z = pageZoom();
    const cells = headRef.current ? [...headRef.current.children] : [];
    const start = {};
    columns.forEach((c, i) => { if (cells[i]) start[c.key] = cells[i].getBoundingClientRect().width / z; });
    const x0 = e.clientX, key = columns[idx].key, w0 = start[key] || 80;
    const held = {};
    if (keepOthers) columns.slice(0, idx).forEach((c) => {
      if (start[c.key] && !(widths && widths[c.key]) && !/^[\d.]+px$/.test(c.width || "")) held[c.key] = start[c.key];
    });
    const base = keepOthers ? { ...widths, ...held } : start;
    let cur = keepOthers ? null : { ...start };
    const move = (ev) => { cur = { ...base, [key]: Math.max(36, Math.round(w0 + (ev.clientX - x0) / z)) }; setLive(cur); };
    const up = () => {
      window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up);
      setLive(null);
      if (!cur) return;                // pressed and let go: nothing was dragged
      const out = {};
      columns.slice(0, -1).forEach((c) => { if (cur[c.key] && (!keepOthers || c.key === key || held[c.key])) out[c.key] = Math.round(cur[c.key]); });
      if (onResize) onResize(out);
    };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  const onScroll = () => {
    const el = scroller.current;
    if (el) setView({ top: el.scrollTop, h: el.clientHeight });
  };
  useLayoutEffect(() => {
    onScroll();
    const el = scroller.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(onScroll);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const isSel = (id) => (selected instanceof Set ? selected.has(id) : selected === id);
  const n = rows ? rows.length : 0;
  const first = Math.max(0, Math.floor(view.top / rowHeight) - 10);
  const last = Math.min(n, Math.ceil((view.top + view.h) / rowHeight) + 10);
  const slice = [];
  for (let i = first; i < last; i++) slice.push(i);
  // the rows slide to their new place when the list is sorted, filtered or unfolded (rowslide.js)
  const wrap = useRef(null);
  const slider = useRef(null);
  if (!slider.current) slider.current = rowSlider();
  const list = { rows, rowKey, rowHeight, first, last, flown, ticker };
  slider.current.before(list, wrap.current, scroller.current);
  // PAD-2346: files landing
  const came = useRef(null);
  if (!came.current) came.current = arrivals();
  const now = performance.now();
  const landed = waiting ? came.current.see(slice.map((i) => ({ id: rowKey(rows[i], i), row: rows[i], waiting: !!waiting(rows[i]),
    inView: (i + 1) * rowHeight > view.top && i * rowHeight < view.top + view.h })), now) : null;
  const [, tidy] = useState(0);
  useEffect(() => {                // a sweep that is over leaves no class behind
    if (!landed || !landed.size) return;
    const t = setTimeout(() => tidy((x) => x + 1), came.current.left(now) + 20);
    return () => clearTimeout(t);
  });
  const before = useRef(null);     // the list as last drawn
  const holds = waiting || ticker;
  const topWas = holds && before.current && before.current.rows !== rows && scroller.current ? scroller.current.scrollTop : 0;
  useLayoutEffect(() => {
    const old = before.current;
    before.current = holds && rows ? { rows, rowKey } : null;
    if ((!topWas && ticker !== "hold") || !old || !rows || !scroller.current) return;
    const hand = byHand();         // a sort or a filter does as it always did; rows of a running Extract still hold
    if (hand && !ticker && !old.rows.some(waiting)) return;
    const by = shiftOf(old, { rows, rowKey }, Math.floor(topWas / rowHeight), hand);
    if (by) { scroller.current.scrollTop = topWas + by * rowHeight; onScroll(); }
  });
  useLayoutEffect(() => { if (!slider.current.after(list, wrap.current, scroller.current, view.top)) onScroll(); });
  useLayoutEffect(() => () => slider.current.stop(), []);
  // keep the selected row in view when it changes from outside
  const selKey = selected instanceof Set ? null : selected;
  // ... and when Find anything (PAD-2546) goes to the row that was selected already
  const [nudge, setNudge] = useState(0);
  useEffect(() => {
    const again = () => setNudge((n) => n + 1);
    window.addEventListener("pad-reveal", again);
    return () => window.removeEventListener("pad-reveal", again);
  }, []);
  // (the list's box has no transition: reduced motion gives every element a .01ms one, and a frame of the old height
  // would stop the scroll at the old end)
  // ... once: when the row is picked before the list that has it is in, the row is shown as soon as it is there
  const shownFor = useRef(null);
  useEffect(() => {
    const was = shownFor.current;
    if (was && was.selKey === selKey && was.nudge === nudge) return;
    if (selKey == null) { shownFor.current = null; return; }
    if (!scroller.current || !rows) return;
    const idx = rows.findIndex((r, i) => rowKey(r, i) === selKey);
    if (idx < 0) { shownFor.current = null; return; }
    shownFor.current = { selKey, nudge };
    const el = scroller.current;
    const y = idx * rowHeight;
    if (y < el.scrollTop) el.scrollTop = y;
    else if (y + rowHeight > el.scrollTop + el.clientHeight - rowHeight) el.scrollTop = y - el.clientHeight + rowHeight * 2;
  }, [selKey, nudge, rows]);
  // PAD-2618: the rows an Undo or Redo changed.  The rows may be drawn a moment after the mark is given.
  const [undone, setUndone] = useState(null);      // the keys that are marked
  const news = useRef(null);
  if (!news.current) news.current = { fresh: freshSeq(), keys: null, till: 0, off: null };
  useEffect(() => {
    const nw = news.current;
    if (nw.fresh(mark) && (mark.keys || []).length) {
      nw.keys = new Set(mark.keys);
      nw.till = performance.now() + 2500;
      if (nw.off) { nw.off(); nw.off = null; }
      setUndone(null);
    }
    const el = scroller.current;
    if (!nw.keys || !el || !rows) return;
    if (performance.now() > nw.till) { nw.keys = null; return; }
    const idx = rows.findIndex((r, i) => nw.keys.has(rowKey(r, i)));
    if (idx < 0) return;
    const keys = nw.keys;
    nw.keys = null;
    let timer = 0, land = null;
    // a frame later: the list has its new height and its rows have begun to slide
    const raf = requestAnimationFrame(() => {
      const to = scrollFor(idx * rowHeight, rowHeight, el.scrollTop, el.clientHeight, headRef.current ? headRef.current.offsetHeight : 0);
      if (to != null) el.scrollTo({ top: to, behavior: scrollWay() });
      land = whenLanded(() => el.scrollTop, () => {
        setUndone(keys);
        timer = setTimeout(() => { nw.off = null; setUndone(null); }, MARK_MS);
      });
    });
    nw.off = () => { cancelAnimationFrame(raf); if (land) land(); clearTimeout(timer); };
  }, [mark && mark.seq, rows]);
  useEffect(() => () => { if (news.current.off) news.current.off(); }, []);
  // PAD-2671: a row an agent changed may be one that is not drawn: the list goes to it
  const has = useRef(null);
  has.current = (keys) => {
    const el = scroller.current, want = new Set(keys.map(String));
    const idx = rows && el ? rows.findIndex((r, i) => want.has(String(rowKey(r, i)))) : -1;
    if (idx < 0) return;
    const to = scrollFor(idx * rowHeight, rowHeight, el.scrollTop, el.clientHeight, headRef.current ? headRef.current.offsetHeight : 0);
    if (to != null) el.scrollTop = to;
  };
  useEffect(() => (agent ? revealsRows(agent, (keys) => has.current(keys)) : undefined), [agent]);
  // the row last clicked or stepped to: with several rows selected the arrows go on from it
  // (PAD-508: they went back to the top row)
  const atRef = useRef(null);
  const onKey = (e) => {
    if (!rows || !n || !onSelect) return;
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Enter") return;
    e.preventDefault();
    const from = selected instanceof Set && selected.has(atRef.current) ? atRef.current : selKey;
    let idx = rows.findIndex((r, i) => rowKey(r, i) === from);
    if (e.key === "Enter") { if (idx >= 0 && onActivate) onActivate(rows[idx], idx); return; }
    idx = e.key === "ArrowDown" ? Math.min(n - 1, idx + 1) : Math.max(0, idx - 1);
    atRef.current = rowKey(rows[idx], idx);
    onSelect(rows[idx], idx, e);
  };
  const takesFile = (r, i) => !!onFileDrop && (!fileDropOk || !!fileDropOk(r, i));
  const fileDrop = (r, i, id) => !takesFile(r, i) ? {} : {
    onDragOver: (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      if (dropOn !== id) setDropOn(id);
    },
    onDragLeave: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDropOn((d) => (d === id ? null : d)); },
    onDrop: async (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      setDropOn(null);
      if (await armDrop(e)) onFileDrop(r, i);
    },
  };
  return html`<div class=${cx("tbl", cls)} style=${style}>
    <div class="scroller" ref=${scroller} onScroll=${onScroll} tabindex="0" onKeyDown=${onKey}>
      ${header ? html`<div class="tr th" ref=${headRef} style=${`grid-template-columns:${template}`}>
        ${columns.map((c, ci) => html`<span class=${cx("c", c.num && "num")} style="position:relative;overflow:visible" ...${tip(c.title)}>${c.sort && onSort
          ? html`<button type="button" onClick=${() => onSort(c.sort)}>${c.label}${sort && sort.key === c.sort ? (sort.desc ? " ▼" : " ▲") : ""}</button>`
          : c.label}${resizable && ci < columns.length - 1 ? html`<span class="col-grip" aria-hidden="true" onMouseDown=${(e) => startResize(e, ci)}></span>` : null}</span>`)}
      </div>` : null}
      ${n === 0 ? (typeof empty === "function" ? empty({ columns, template, rowHeight }) : empty || null) : html`<div ref=${wrap} style=${`height:${n * rowHeight}px;position:relative;transition-property:none`}>
        ${slice.map((i) => {
          const r = rows[i];
          const id = rowKey(r, i);
          const land = landed && landed.get(id);
          return html`<div key=${id} class=${cx("tr", (onSelect || onActivate) && "click", isSel(id) && "sel", dropOn === id && "drop-on",
              takesFile(r, i) && "takes-file", landing && landing.row === id && "row-set", land && "row-landed", rowClass && rowClass(r, i))}
            data-ak=${agent ? id : undefined} data-rk=${landing || marked ? id : undefined} data-undone=${undone && undone.has(id) ? "" : undefined}
            style=${`grid-template-columns:${template};position:absolute;left:0;right:0;top:${i * rowHeight}px;height:${rowHeight}px${land ? `;--land:${land.delay}ms` : ""}`}
            onClick=${(e) => { atRef.current = id; if (onSelect) onSelect(r, i, e); }}
            onDblClick=${() => onActivate && onActivate(r, i)}
            onContextMenu=${onContext ? (e) => { e.preventDefault(); onContext(r, i, e); } : undefined}
            ...${fileDrop(r, i, id)}>
            ${columns.map((c) => html`<span class=${cx("c", c.num && "num", c.cls, land && land.filled.has(c.key) && "fills")} title=${c.titleOf ? c.titleOf(r) : undefined}>${c.render ? c.render(r, i) : r[c.key]}</span>`)}
          </div>`;
        })}
      </div>`}
    </div>
  </div>`;
}

// ------------------------------------------------------------------ menus
let menuHost = null;
// *text* on the clipboard
export function copyText(text) {
  if (!text) return;
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).catch(() => {});
  else {
    const t = document.createElement("textarea");
    t.value = text; document.body.appendChild(t); t.select();
    try { document.execCommand("copy"); } catch (e) { /* ignore */ }
    t.remove();
  }
}

// Under its anchor's box *r*, or over it when there is no room below, inside the window
function placeMenu(el, r, align) {
  const z = pageZoom();
  const R = { left: r.left / z, right: r.right / z, top: r.top / z, bottom: r.bottom / z };
  const vw = window.innerWidth / z, vh = window.innerHeight / z;
  let x = align === "right" ? R.right - el.offsetWidth : R.left;
  let y = R.bottom + 4;
  x = Math.max(8, Math.min(vw - el.offsetWidth - 8, x));
  if (y + el.offsetHeight > vh - 8) y = Math.max(8, R.top - el.offsetHeight - 4);
  el.style.left = x + "px"; el.style.top = y + "px";
}

export function openMenu(anchor, items, { align = "left" } = {}) {
  shutMenu(false);
  dropLeavingMenus();
  menuHost = document.createElement("div");
  document.body.appendChild(menuHost);
  const r = anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: anchor.x, bottom: anchor.y, right: anchor.x, top: anchor.y };
  const close = () => closeMenu();
  const onDoc = (e) => { if (menuHost && !menuHost.contains(e.target)) close(); };
  const onEsc = (e) => { if (e.key === "Escape") close(); };
  setTimeout(() => { document.addEventListener("mousedown", onDoc); document.addEventListener("keydown", onEsc); }, 0);
  menuHost._cleanup = () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onEsc); };
  const Menu = () => {
    const ref = useRef(null);
    useLayoutEffect(() => {
      const el = ref.current;
      if (!el) return;
      placeMenu(el, r, align);
      const first = el.querySelector("button:not(:disabled)");
      if (first) first.focus();
    }, []);
    const [sub, setSub] = useState(null);           // {items, top, left}
    const openSub = (e, it) => {
      const z = pageZoom();
      const r2 = e.currentTarget.getBoundingClientRect();
      const vw = window.innerWidth / z;
      // flip to the left when there is no room on the right
      const right = r2.right / z + 2, left = r2.left / z - 242;
      setSub({ items: it.submenu, top: r2.top / z - 6, left: right + 240 > vw && left > 8 ? left : right, key: it.label });
    };
    // PAD-1671: the arrow keys walk a menu, as in every other program (Tab still does); Right opens a submenu,
    // Left comes back out of it
    const onKey = (e) => {
      const k = e.key;
      if (k !== "ArrowDown" && k !== "ArrowUp" && k !== "Home" && k !== "End" && k !== "ArrowLeft") return;
      const here = document.activeElement && document.activeElement.closest(".menu");
      if (!here || !ref.current || !ref.current.contains(here)) return;
      e.preventDefault(); e.stopPropagation();
      if (k === "ArrowLeft") {
        if (here !== ref.current) { const b = ref.current.querySelector(":scope > button[aria-haspopup]"); setSub(null); if (b) b.focus(); }
        return;
      }
      const btns = [...here.querySelectorAll(":scope > button:not(:disabled)")];
      if (!btns.length) return;
      const at = btns.indexOf(document.activeElement);
      const to = k === "Home" ? 0 : k === "End" ? btns.length - 1 : (at + (k === "ArrowDown" ? 1 : -1) + btns.length) % btns.length;
      btns[to].focus();
    };
    return html`<div class="menu" ref=${ref} role="menu" style="left:-9999px;top:0" onKeyDown=${onKey}>
      ${items.filter(Boolean).map((it) => it.sep ? html`<div class="msep"></div>`
        : it.header ? html`<div class="mh eyebrow">${it.header}</div>`
        : it.submenu ? html`<button type="button" role="menuitem" aria-haspopup="true" class="mi" data-guide=${it.guide} disabled=${!!it.disabled} ...${tip(it.title)}
            onMouseEnter=${(e) => openSub(e, it)} onClick=${(e) => openSub(e, it)}
            onKeyDown=${(e) => { if (e.key === "ArrowRight" || e.key === "Enter" || e.key === " ") { e.preventDefault(); const b = e.currentTarget; openSub(e, it);
              setTimeout(() => { const f = b.parentElement && b.parentElement.querySelector(".menu button:not(:disabled)"); if (f) f.focus(); }, 0); } }}>
            ${it.icon ? html`<${Icon} name=${it.icon} cls=${"mi-" + it.icon} />` : null}${it.mark ? html`<span class=${"mi-mark " + it.mark} aria-hidden="true"></span>` : null}<span>${it.label}</span><span class="k">▸</span></button>`
        : html`<button type="button" role="menuitem" class="mi" data-guide=${it.guide} disabled=${!!it.disabled} onMouseEnter=${() => setSub(null)}
            onClick=${() => { close(); it.onClick && it.onClick(); }} ...${tip(it.title)}>
            ${it.checked != null ? html`<span style="width:14px">${it.checked ? "✓" : ""}</span>` : null}${it.icon ? html`<${Icon} name=${it.icon} cls=${"mi-" + it.icon} />` : null}
            ${it.mark ? html`<span class=${"mi-mark " + it.mark} aria-hidden="true"></span>` : null}<span class=${it.raw ? "notr" : undefined}>${it.label}</span>${it.kbd ? html`<span class="k">${it.kbd}</span>` : null}</button>`)}
      ${sub ? html`<div class="menu" role="menu" key=${sub.key}
          style=${`left:${Math.min(sub.left, window.innerWidth / pageZoom() - 240)}px;top:${Math.max(8, Math.min(sub.top, window.innerHeight / pageZoom() - 40 - 32 * sub.items.length))}px`}>
        ${sub.items.filter(Boolean).map((it) => it.sep ? html`<div class="msep"></div>`
          : it.header ? html`<div class="mh eyebrow">${it.header}</div>`
          : html`<button type="button" role="menuitem" class="mi" data-guide=${it.guide} disabled=${!!it.disabled}
              onClick=${() => { close(); it.onClick && it.onClick(); }} ...${tip(it.title)}>
              ${it.checked != null ? html`<span style="width:14px">${it.checked ? "✓" : ""}</span>` : null}${it.icon ? html`<${Icon} name=${it.icon} cls=${"mi-" + it.icon} />` : null}
              ${it.mark ? html`<span class=${"mi-mark " + it.mark} aria-hidden="true"></span>` : null}<span class=${it.raw ? "notr" : undefined}>${it.label}</span>${it.kbd ? html`<span class="k">${it.kbd}</span>` : null}</button>`)}
      </div>` : null}
    </div>`;
  };
  render(html`<${Menu} />`, menuHost);
}
export function closeMenu() { shutMenu(true); }
// fade: it leaves with a fade, unless another menu takes its place
function shutMenu(fade) {
  if (!menuHost) return;
  if (menuHost._cleanup) menuHost._cleanup();
  const picture = fade ? pictureOf(menuHost.querySelector(".menu")) : null, boxClass = menuHost.className;
  render(null, menuHost);
  menuHost.remove();
  menuHost = null;
  leaveMenu(picture, boxClass);
}

// PAD-2624: a drop-down with a search box over its list, for a list too long to read through (a game's songs). Every
// word typed has to be in the row, in any order. The arrow keys walk the rows, Enter picks and Escape closes; typing on
// the closed field starts a search. An option with an empty value ("(pick a song)") is not part of a search.
const plainText = (t) => String(t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
export function searchRows(rows, q) {
  const words = plainText(q).split(/\s+/).filter(Boolean);
  return words.length ? rows.filter((o) => { const t = plainText(o.label); return String(o.value) !== "" && words.every((w) => t.includes(w)); }) : rows;
}

function PickPop({ r, options, value, onPick, close, start, search, none }) {
  const [q, setQ] = useState(start || "");
  const rows = searchRows(options, q);
  const [at, setAt] = useState(start ? 0 : Math.max(0, options.findIndex((o) => String(o.value) === value)));
  const box = useRef(null), input = useRef(null), list = useRef(null);
  useLayoutEffect(() => {
    const el = box.current;
    el.style.minWidth = r.width / pageZoom() + "px";
    // it keeps the whole list's size while a search shortens it, so the search box stays put
    el.style.width = el.offsetWidth + "px"; el.style.height = el.offsetHeight + "px";
    placeMenu(el, r, "left");
    input.current.focus();
  }, []);
  useLayoutEffect(() => {
    const row = list.current.children[at];
    if (row) row.scrollIntoView({ block: "nearest" });
  }, [at, q]);
  const onKey = (e) => {
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, PageDown: at + 8, PageUp: at - 8 }[e.key];
    if (to != null) { e.preventDefault(); setAt(Math.max(0, Math.min(rows.length - 1, to))); }
    else if (e.key === "Enter") { e.preventDefault(); if (rows[at]) onPick(rows[at].value); }
    else if (e.key === "Tab") { e.preventDefault(); close(); }
  };
  return html`<div class="menu pick-pop" ref=${box} style="left:-9999px;top:0" onKeyDown=${onKey}>
    <div class="field sm"><${Icon} name="search" /><input ref=${input} type="text" value=${q} placeholder=${search} aria-label=${search}
      role="combobox" aria-expanded="true" aria-controls="pick-rows" aria-activedescendant=${rows[at] ? "pick-row-" + at : undefined}
      autocomplete="off" spellcheck="false" onInput=${(e) => { setQ(e.target.value); setAt(0); }} /></div>
    <div class="pick-rows" id="pick-rows" role="listbox" ref=${list}>
      ${rows.map((o, i) => html`<div key=${o.value} id=${"pick-row-" + i} role="option" aria-selected=${String(o.value) === value}
        class=${cx("mi", i === at && "at")} onMouseMove=${() => { if (i !== at) setAt(i); }} onClick=${() => onPick(o.value)}>
        <span class="pick-tick">${String(o.value) === value ? "✓" : ""}</span><span>${o.label}</span></div>`)}
    </div>
    ${rows.length ? null : html`<div class="pick-none small muted">${none}</div>`}
  </div>`;
}

export function SearchSelect({ value, options, onChange, disabled, width, title, label, search, none }) {
  const field = useRef(null), mine = useRef(null);
  const [open, setOpen] = useState(false);
  const val = String(value ?? "");
  const now = options.find((o) => String(o.value) === val);
  // the field gone from the page takes its list along
  useEffect(() => () => { if (mine.current && mine.current === menuHost) closeMenu(); }, []);
  const show = (start) => {
    if (disabled) return;
    const el = field.current, r = el.getBoundingClientRect();
    shutMenu(false);
    dropLeavingMenus();
    const host = menuHost = mine.current = document.createElement("div");
    document.body.appendChild(host);
    const onDoc = (e) => { if (!host.contains(e.target) && !el.contains(e.target)) closeMenu(); };
    const back = () => { closeMenu(); el.focus(); };
    const onEsc = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); back(); } };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onEsc, true);
    host._cleanup = () => {
      document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onEsc, true); setOpen(false);
    };
    setOpen(true);
    render(html`<${PickPop} r=${r} options=${options} value=${val} start=${start} search=${search} none=${none} close=${back}
      onPick=${(v) => { back(); if (String(v) !== val) onChange(v); }} />`, host);
  };
  const onKey = (e) => {
    if (open || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); show(""); }
    else if (e.key.length === 1 && e.key !== " ") { e.preventDefault(); e.stopPropagation(); show(e.key); }
  };
  return html`<button type="button" ref=${field} class=${cx("field sm pick", disabled && "disabled")} disabled=${!!disabled}
      style=${width ? `width:${width}px` : undefined} aria-haspopup="listbox" aria-expanded=${open} aria-label=${label && now ? label + ": " + now.label : label}
      onClick=${() => (open ? closeMenu() : show(""))} onKeyDown=${onKey} ...${tip(title)}>
    <span class="ellip">${now ? now.label : ""}</span><span class="caret">▾</span>
  </button>`;
}

// A pane whose content is switched in place (the pages inside a mode): give the ref to the pane and it comes in the way
// a tab does each time key changes.
export function useEnter(key) {
  const ref = useRef(null), was = useRef(key);
  useLayoutEffect(() => {
    if (was.current === key) return;
    was.current = key;
    enterPage(ref.current);
  }, [key]);
  return ref;
}

// ----------------------------------------------------------------- modal
// A page-local dialog (the tab owns its open/closed state).
export function menuOpen() { return !!menuHost; }
// Escape and Enter belong to the dialog on top: the last .scrim in the page.
export function isTopScrim(el) {
  if (!el) return false;
  const all = document.querySelectorAll(".scrim");
  return all.length > 0 && all[all.length - 1] === el;
}

// PAD-1000: remember="<name>" lets the dialog be moved (drag its title bar) and resized (drag
// its corner); where it was left and its size are kept under pad.modal.<name> for next time, and a
// double-click on the title bar puts it back in the middle at its own size.
const MODAL_MIN_W = 360, MODAL_MIN_H = 220;
function loadGeom(name) {
  try { const g = JSON.parse(localStorage.getItem("pad.modal." + name) || "null");
    return g && g.w > 0 && g.h > 0 ? g : null; } catch (e) { return null; }
}
function saveGeom(name, g) {
  try { if (g) localStorage.setItem("pad.modal." + name, JSON.stringify(g)); else localStorage.removeItem("pad.modal." + name); } catch (e) { /* private mode */ }
}
// the geometry kept on the page: no bigger than the page, and all of it on the page
function fitGeom(g) {
  const z = pageZoom(), vw = window.innerWidth / z, vh = window.innerHeight / z;
  const w = Math.max(Math.min(MODAL_MIN_W, vw), Math.min(g.w, vw)), h = Math.max(Math.min(MODAL_MIN_H, vh), Math.min(g.h, vh));
  return { x: Math.max(0, Math.min(g.x, vw - w)), y: Math.max(0, Math.min(g.y, vh - h)), w, h };
}

// sticky: a click outside does not close it (Simon, 2026-12-16: "I clicked away and ... lost that window with no way to
// get it back") - for a dialog whose answer or result matters; Escape and its own buttons still do
// dock: the key of the job this window is for (webui/job_dock.py): closed while that runs, it folds into the status bar
export function Modal({ title, icon, onClose, wide, xwide, children, footer, cls = "", remember, sticky, dock }) {
  const scrimRef = useRef(null);
  const boxRef = useRef(null);
  useDockWindow(dock, boxRef);
  const [geom, setGeom] = useState(() => (remember ? loadGeom(remember) : null));
  const [, setVp] = useState(0);
  useEffect(() => {
    if (!remember) return undefined;
    const onResize = () => setVp((n) => n + 1);       // re-fit to the page's new size
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [remember]);
  // a drag of the title bar (move) or the corner grip (size), from where the dialog is now
  const startDrag = (e, sizing) => {
    if (e.button !== 0 || (!sizing && e.target.closest("button"))) return;
    e.preventDefault();
    const z = pageZoom(), r = boxRef.current.getBoundingClientRect();
    const g0 = { x: r.left / z, y: r.top / z, w: r.width / z, h: r.height / z };
    const x0 = e.clientX, y0 = e.clientY;
    let cur = g0;
    const move = (ev) => {
      const dx = (ev.clientX - x0) / z, dy = (ev.clientY - y0) / z;
      cur = fitGeom(sizing ? { ...g0, w: Math.max(MODAL_MIN_W, g0.w + dx), h: Math.max(MODAL_MIN_H, g0.h + dy) }
        : { ...g0, x: g0.x + dx, y: g0.y + dy });
      setGeom(cur);
    };
    const up = () => {
      window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up);
      const out = { x: Math.round(cur.x), y: Math.round(cur.y), w: Math.round(cur.w), h: Math.round(cur.h) };
      setGeom(out); saveGeom(remember, out);
    };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  const reset = (e) => { if (e.target.closest("button")) return; setGeom(null); saveGeom(remember, null); };
  const g = remember && geom ? fitGeom(geom) : null;
  useEffect(() => {
    // Escape closes an open menu first, not the dialog under it
    const onKey = (e) => {
      if (e.key !== "Escape" || !onClose || menuHost || !isTopScrim(scrimRef.current)) return;
      e.preventDefault(); onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return html`<div class="scrim" ref=${scrimRef} onMouseDown=${(e) => { if (e.target === e.currentTarget && onClose && !sticky) onClose(); }}>
    <div class=${cx("modal", wide && "wide", xwide && "xwide", remember && "movable", g && "placed", cls)} ref=${boxRef}
      data-dock=${dock} role="dialog" aria-modal="true" aria-label=${title}
      style=${g ? `left:${g.x}px;top:${g.y}px;width:${g.w}px;height:${g.h}px` : null}>
      <div class="hd" onMouseDown=${remember ? (e) => startDrag(e, false) : null}
        onDblClick=${remember ? reset : null}>${icon ? html`<${Icon} name=${icon} cls="lg" />` : null}<span class="h2">${title}</span>
        ${onClose ? html`<${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${onClose} />` : null}</div>
      <div class="bd">${children}</div>
      ${footer ? html`<div class="ft">${footer}</div>` : null}
      ${remember ? html`<span class="modal-grip" aria-hidden="true" onMouseDown=${(e) => startDrag(e, true)}></span>` : null}
    </div>
  </div>`;
}

// ---------------------------------------------------------------- helpers
export function fmtBytes(n) {
  if (n == null || isNaN(n)) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0; let v = Number(n);
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return (i === 0 ? v : v.toFixed(v < 10 ? 1 : 0)) + " " + u[i];
}
export function fmtClock(sec) {
  if (sec == null || isNaN(sec)) return "";
  sec = Math.max(0, Math.floor(sec));
  const m = Math.floor(sec / 60), s = sec % 60;
  return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
}
export function mediaUrl(path) {
  const t = new URLSearchParams(location.search).get("t") || "";
  return "/media?t=" + encodeURIComponent(t) + "&p=" + encodeURIComponent(path);
}
// PAD-2282: a small copy of a picture for a list cell. w, h: the cell's picture in CSS pixels; ver: anything that changes
// when the file does, where the caller knows it. Asked for at the size the screen draws it (a hi-dpi screen, Zoom),
// in a few steps so zooming doesn't make a new set each time.
const THUMB_STEPS = [1, 1.5, 2, 3, 4, 6];
export function thumbUrl(path, w, h, ver = "") {
  const px = (window.devicePixelRatio || 1) * (parseFloat(document.documentElement.style.zoom) || 1);
  const k = THUMB_STEPS.find((x) => x >= px - 0.01) || THUMB_STEPS[THUMB_STEPS.length - 1];
  return mediaUrl(path).replace("/media?", "/thumb?") + `&w=${Math.ceil(w * k)}&h=${Math.ceil(h * k)}`
    + (ver ? "&v=" + encodeURIComponent(ver) : "");
}
export { call, setField, holdUnsent, dropUnsent };
