// The settings Find anything (find.js, PAD-2546) can open whose names are written in a tab's own page: Play options, Network,
// Start menu, Color profile and the like. A new card worth finding gets a line here, and tests/test_pad2546_find.py checks
// that its selector is still drawn by some page.
// tab, sub: the tab and its page (core/subpages.js); sel: the section (core/goto.js); label: its title, as the page writes
// it; words: other names for it; when(s): whether the tab shows it now, from the tab's own state.
const po = (sub, sel, label, words, when) => ({ tab: "playopts", sub, sel: ".goto-" + sel, label, words, when });
const net = (sub, sel, label, words, when) => ({ tab: "network", sub, sel: ".goto-" + sel, label, words, when });
const at = (tab, sel, label, words, when) => ({ tab, sel, label, words, when });

const builds = (cap) => (s) => s[cap] && !s.direct_mode;       // Write: not when it writes the card itself
const screenless = (n) => n.maker === "cgc";                   // Network: the machine has buttons but no screen view

export const PLACES = [
  po("", "prolonged_comp", "Prolonged Competition", "tournament extra ball", (s) => s.comp_shown),
  po("", "timed_game", "Timed game", "minutes clock countdown time limit same time each player league", (s) => s.timed_shown),
  po("", "idle", "Inactivity pauses timers", "idle pause timer", (s) => s.idle_shown),
  po("", "saved_ask", "Ask about saved progress", "save progression insider story start over question", (s) => s.ask_shown),
  po("", "wifi_qr", "Phone Wi-Fi QR codes", "wireless network password scan", (s) => s.wqr_shown),
  po("", "lamp_colours", "Lamp colors", "insert colors lights retheme playfield", (s) => s.lampc_shown),
  po("", "colour_blind", "Color-blind insert colors", "colorblind lights accessibility", (s) => s.cvd_shown),
  po("", "spoken_scores", "Spoken scores", "voice read aloud accessibility", (s) => s.spk_shown),
  po("", "captions", "Captions", "subtitles callouts deaf accessibility", (s) => s.cap_shown),
  po("handicap", "difficulty", "Game difficulty", "easy hard", (s) => s.diff_shown),
  po("handicap", "handicap", "Handicap per player", "balance easier harder", (s) => s.hand_shown),
  po("coop", "coop-play", "Co-op play", "cooperative team players together"),
  po("coop", "coop-styles", "Styles offered", "co-op team styles"),
  po("coop", "coop-rows", "Service menu rows", "co-op operator"),
  po("online", "online-play", "Online co-op", "internet cooperative"),
  po("online", "online-row", "Service menu: Online Co-op", "internet operator"),
  po("insider", "insider", "Offline Insider", "insider connected achievements login"),
  po("insider", "home-team", "Home Team", "insider players initials"),
  po("encounters", "encounters", "Your encounters", "pokemon biome"),
  po("battle", "battle", "Battle", "versus head to head"),
  po("battle", "battle-tourney", "Allies and tournament", "battle"),
  po("battle", "battle-colors", "Simplified colors and helper text", "battle"),
  po("flipper", "flipper", "Flipper Techniques", "practice lesson"),
  net("feed", "score-feed", "Score feed", "live scores stream"),
  net("feed", "online-coop", "Online co-op", "internet server"),
  net("feed", "mode-boards", "Mode boards", "leaderboard high scores"),
  net("lights", "room-lights", "Room lights", "hue wled smart lamps"),
  net("wifi", "net-wifi", "Wi-Fi", "wireless ssid password"),
  net("remote", "net-remote", "Remote access", "ssh login"),
  net("screen", "net-screen", "Machine screen", "watch stream display service buttons", (n) => !screenless(n)),
  net("screen", "net-service", "Service buttons", "remote operator menu", screenless),
  net("screen", "net-buttons", "Remote buttons", "press flipper start", (n) => n.buttons_offered),
  net("phone", "net-phone", "Phone page", "qr mobile"),
  net("phone", "net-alerts", "Phone alerts", "ntfy push notification notice beaten high score problem"),
  net("phone", "net-shows", "What the page shows", "phone"),
  net("phone", "net-photos", "Champion photos", "phone camera high score",
    (n) => (n.champions || []).length > 0 || !!(n.phone && n.phone.on && n.phone.parts && n.phone.parts.photos)),
  net("trophies", "net-trophies", "Trophies", "goals achievements award achievement cup"),
  net("twitch", "net-twitch", "Twitch chat", "stream viewers vote votes channel bot"),
  net("twitch", "net-twitch-picks", "What chat can pick", "twitch vote choices award handicap"),
  net("care", "net-care", "Machine care", "maintenance cleaning"),
  net("care", "net-scores", "High scores", "remove delete change initials fake score reset champion",
    (n) => (n.scores_makers || []).includes(n.maker)),
  at("attractmenu", ".goto-start-menu", "Timing", "start menu countdown seconds"),
  at("attractmenu", ".goto-start-menus", "Custom start menus", "attract"),
  at("defaults", ".dflt-card-coin", "Coin door", "", (s) => s.coin_offer),
  at("defaults", ".dflt-card-wizard", "Final wizard", "end game", (s) => s.wizard_offer),
  at("defaults", ".dflt-card-topper", "Topper", "installed accessory", (s) => s.topper_offer),
  at("defaults", ".dflt-card-hs", "High Scores", "champion initials default", (s) => (s.hs || []).length > 0),
  at("color", ".cp-controls", "Adjust", "brightness contrast saturation hue"),
  at("color", ".cp-ranges", "Color ranges", ""),
  at("color", ".cp-curve-ed", "Curves", "gamma"),
  at("color", ".cp-make", "Make your own profile", "lut"),
  at("color", ".cp-which", "Which files", "color", (s) => s.per_file && s.mode === "assets"),
  at("write", ".goto-editions", "Edition", "pro premium le model", builds("editions_cap")),
  at("write", ".goto-picture", "Picture settings", "brightness screen", builds("picture_cap")),
  at("write", ".goto-project-card", "Project on the card", "backup", builds("project_card_cap")),
  at("multiboot", ".mb-menu", "Boot menu", "selector pick game startup"),
];

/** The places the tabs show now. tabs: shell.tabs; state: every tab's state by its ns. */
export function placesNow(tabs, state) {
  const on = new Set(tabs.map((x) => x.ns));
  const now = PLACES.filter((p) => {
    const s = state[p.tab] || {};
    if (!on.has(p.tab) || (p.when && !p.when(s))) return false;
    return !p.sub || (s.subs || []).some((x) => x.key === p.sub);
  });
  // and the tabs' own pages in the left column that no card above is named after
  for (const tab of ["playopts", "network"].filter((x) => on.has(x))) {
    for (const x of (state[tab] || {}).subs || []) {
      if (!now.some((p) => p.tab === tab && p.label === x.label)) now.push({ tab, sub: x.key, sel: "", label: x.label });
    }
  }
  return now;
}
