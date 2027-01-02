// Which clips this page's engine plays as they are, and the kind of copy it plays for the rest.

const probe = typeof document !== "undefined" ? document.createElement("video") : null;
const can = (t) => { try { return !!(probe && probe.canPlayType(t)); } catch (e) { return false; } };
const H264 = 'video/mp4; codecs="avc1.42E01E"';
const OK_PIX = ["", "yuv420p", "yuvj420p", "yuva420p"];
// Whether this engine plays the clip as it is (Qt WebEngine has no H.264,
// no engine has ProRes or a custom .cdmd); if not, Python makes a copy.
export function enginePlays(f) {
  if (!f || f.backend) return false;
  if (!OK_PIX.includes(f.pix_fmt || "")) return false;
  const c = f.codec || "";
  if (["mp4", "m4v", "mov"].includes(f.ext)) {
    if (c === "h264") return can(H264);
    if (c === "hevc") return can('video/mp4; codecs="hvc1.1.6.L93.B0"');
    if (c === "av1") return can('video/mp4; codecs="av01.0.05M.08"');
    return false;
  }
  if (f.ext === "webm") {
    if (c === "vp9") return can('video/webm; codecs="vp9"');
    if (c === "vp8") return can('video/webm; codecs="vp8"');
    if (c === "av1") return can('video/webm; codecs="av01.0.05M.08"');
    return false;
  }
  if (f.ext === "ogv") return c === "theora" && can('video/ogg; codecs="theora"');
  return false;
}
export const proxyFormat = () => (can(H264) ? "mp4" : "webm");
