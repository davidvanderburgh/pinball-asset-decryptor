// The Advanced box (Simon, 2026-11-19): "add two check boxes to the advanced box in [Scenes] so that images and video
// AND text are separate unlocks. Then I want to match this look in images and videos ... remove the current
// 'advanced' (video) or 'unlocked extracted images' checkbox. This will then mean that images, text and videos can be
// unlocked in any of them". One box, the same on the Scenes, Images and Video tabs (Python: webui/tabs/image_sets.py
// set_unlock / publish_unlocks, namespace "imgsets"): each tick is one setting of the project. On the Images tab it
// also holds the Themes switch.
import { html, IconCheck, tip, call } from "./ui.js";
import { useNs } from "./store.js";
import { ThemesSwitch } from "./image_sets.js";

const TIPS = {
  images: "Locked: the original extracted pictures are locked (blue lock), and only pictures you replace can have the "
    + "individual files color profile baked in. Unlocked: every picture gets a palette, on the Images tab and in Scenes. "
    + "It is staged from its original extracted copy when you build, so building again never corrects it twice. "
    + "Locking it again puts the extracted pictures back as they were.",
  videos: "Locked: the game's own clips are locked, and only clips you replace can have the individual files color "
    + "profile baked in. Unlocked: every clip gets a palette on the Video tab. Locking it again puts them back as they were.",
  text: "Locked: the game's own lines of text are locked, and only lines you add in Scenes can have a color profile. "
    + "Unlocked: every line of text in Scenes gets a palette. Locking it again locks them; their switches come back "
    + "when it is unlocked.",
};

export function UnlockBox({ themes = false }) {
  const sets = useNs("imgsets");
  const img = useNs("images");
  const vid = useNs("video");
  const u = sets.unlock || {};
  const imgOffered = !!(u.offered || (img.color_unlock && img.color_unlock.offered));
  const vidOffered = !!(u.videos_offered || vid.color_offered);
  if (!imgOffered && !vidOffered && !(themes && sets.on)) return null;
  // Simon (2026-11-29): "Rermove extracted from all of them it isn't needed because the tooltip tells the user what it
  // means. Remove the word unlock. Replace the checkbox with a padlock" - Images / Videos / Text, each a padlock
  // (closed = the extracted ones locked, open = unlocked); the tooltip says what it unlocks
  const tick = (kind, label, on) => html`<span ...${tip(TIPS[kind])}><${IconCheck}
      checked=${!!on} cls="small lock-tick" on="unlock" off="lock" label=${label}
      aria=${`Unlock extracted ${label.toLowerCase()}`} onChange=${(v) => call("imgsets.set_unlock", kind, v)} /></span>`;
  const any = (imgOffered && (u.images || u.text)) || (vidOffered && u.videos);
  return html`<div class=${`unlock-box${any ? " on" : ""}`}>
    <span class="look-head">Advanced</span>
    ${themes ? html`<${ThemesSwitch} />` : null}
    ${imgOffered ? tick("images", "Images", u.images) : null}
    ${vidOffered ? tick("videos", "Videos", u.videos) : null}
    ${imgOffered ? tick("text", "Text", u.text) : null}
  </div>`;
}
