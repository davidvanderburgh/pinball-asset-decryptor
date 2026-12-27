// The looks a table and the loading screen can wear (PAD-2541). Each has its colors from the darkest up, its lamps, and
// the words a table's name is made from.
export const THEMES = {
  city: { sky: ["#0b0722", "#24104a", "#571a72", "#a82a7c", "#f2607a"], sun: "#ffc04a", line: "#2fe0ee", metal: "#8d92b8",
    lamps: ["#ff3a8c", "#26d8ff", "#ffd23a", "#a45cff", "#ff7a2a"],
    a: ["VELVET", "CHROME", "DOWNTOWN", "PLASMA", "ROOFTOP"], b: ["TRANSIT", "SKYLINE", "OVERPASS", "ARCADIA", "MONORAIL"] },
  space: { sky: ["#040718", "#0b1740", "#1c3478", "#3a63b4", "#7cb0e8"], sun: "#ffd98a", line: "#ff6a86", metal: "#93a6c4",
    lamps: ["#4aa8ff", "#ffffff", "#ff4a5e", "#ffc83a", "#5affc8"],
    a: ["ORBITAL", "QUIET", "RINGED", "OUTER", "COPPER"], b: ["PARALLAX", "SATELLITE", "PERIGEE", "AIRLOCK", "MOONRISE"] },
  sea: { sky: ["#03101c", "#07304a", "#0c5c74", "#1f9a96", "#8fe0b8"], sun: "#ffe9a0", line: "#ff8a5a", metal: "#8fb2b4",
    lamps: ["#2affd0", "#ff8a3a", "#3a9cff", "#fff0a0", "#ff4a6a"],
    a: ["SALTY", "LANTERN", "SUNKEN", "BRASS", "TIDAL"], b: ["HARBOR", "FATHOM", "LIGHTSHIP", "ANCHORAGE", "CURRENT"] },
  desert: { sky: ["#16070e", "#421222", "#86282a", "#cc5a2c", "#f6a84a"], sun: "#fff0a8", line: "#46dcc8", metal: "#b29a86",
    lamps: ["#ff5a1e", "#ffd040", "#2ee6c4", "#ff2f4e", "#ffffff"],
    a: ["DUSTY", "AMBER", "BURNING", "PAINTED", "CANYON"], b: ["MIRAGE", "MESA", "CARAVAN", "OBELISK", "HORIZON"] },
  peaks: { sky: ["#050e18", "#102c44", "#22566c", "#4a9088", "#c4dca8"], sun: "#fff6d0", line: "#ff9a40", metal: "#9aaeb0",
    lamps: ["#ffb02a", "#5adcff", "#7cff6a", "#ff5a3a", "#fff4d0"],
    a: ["NORTHERN", "FROSTED", "TIMBER", "ECHO", "HIGH PASS"], b: ["SUMMIT", "GONDOLA", "RIDGELINE", "CAMPFIRE", "AVALANCHE"] },
  circuit: { sky: ["#030d0c", "#06302a", "#0c5a42", "#1c9a58", "#9af070"], sun: "#eaff8a", line: "#ff58b0", metal: "#8fb09c",
    lamps: ["#7cff3a", "#ff3aa4", "#30e0ff", "#ffe23a", "#ff6a2a"],
    a: ["STATIC", "PARALLEL", "BINARY", "MAGNETIC", "COLD"], b: ["RELAY", "SOLENOID", "OVERCLOCK", "CAPACITOR", "MAINFRAME"] },
};
