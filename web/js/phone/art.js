// phone/art.js: the pictures of the phone page (issue #106): portraits, icons, hearts and gems, combat dice faces.
//
// What it owns: small functions that return markup, in the look of the approved mockups (the claude.ai canvas linked
// from issue #106). What it does not: read game/state or decide anything; screens.js passes it what to draw.
//
// Portraits are web/portraits/<id>.webp, photographed from the 3D models by scripts/make_portraits.py, so the phone
// loads no 3D at all. A figure without one shows its letter on its color instead (see the error handler in main.js:
// an <img data-alt="..."> tries that file next, and a medal whose picture fails gets the class "noimg").
import { esc, HERO_META, MON_META } from "../board/core.js";

// The file id of a figure's portrait: a hero or ally id, a named monster's name ("witch_lord"), or a monster type.
const portraitId = name => String(name).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
const MONSTER_COLOR = "#6f8f4a";
const ZARGON_COLOR = "#9b3b4a";

// Who a figure is, for a medal: {src, alt (another file to try), color, letter, name}.
function heroArt(id) {
  const m = HERO_META[id] || {};
  return { src: `portraits/${portraitId(id)}.webp`, color: m.color || "#8a6d1f", letter: m.init || "?", name: m.label || id };
}
function monsterArt(mon) {
  const t = (mon && mon.t) || "";
  const name = (mon && mon.name) || (MON_META[t] ? MON_META[t][0] : t);
  const own = mon && mon.name ? portraitId(mon.name) : null;
  return { src: `portraits/${own || portraitId(t)}.webp`, alt: own ? `portraits/${portraitId(t)}.webp` : "",
           color: MONSTER_COLOR, letter: (name || "?")[0].toUpperCase(), name };
}
const zargonArt = () => ({ src: "portraits/zargon.webp", color: ZARGON_COLOR, letter: "M", name: "Malakor" });

// A round portrait. ``ring``: the frame's color (brass by default, red for an enemy); ``glow``: a colored halo.
function medal(art, size, { ring = "", glow = "", cls = "" } = {}) {
  const style = [`--sz:${size}px`, `--c:${art.color}`, ring ? `--ring:${ring}` : "", glow ? `--glow:${glow}` : ""].filter(Boolean).join(";");
  return `<span class="medal ${cls}" style="${style}" data-letter="${esc(art.letter)}">`
    + `<img src="${esc(art.src)}"${art.alt ? ` data-alt="${esc(art.alt)}"` : ""} alt="" draggable="false"></span>`;
}
// A tall framed portrait (the join tiles, the attacker on the Defend screen).
function portraitBox(art, cls = "") {
  return `<span class="pbox ${cls}" style="--c:${art.color}" data-letter="${esc(art.letter)}">`
    + `<img src="${esc(art.src)}"${art.alt ? ` data-alt="${esc(art.alt)}"` : ""} alt="" draggable="false"></span>`;
}

// ---- icons: stroke drawings on a 24 x 24 grid ----
const ICON = {
  sword: '<path d="M14.5 3.5H20.5V9.5L9.5 20.5 3.5 14.5z"/><path d="M6 13l5 5M3 21l3-3M17 4l3 3"/>',
  shield: '<path d="M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z"/>',
  boot: '<path d="M8 3h6v8l5 2.3c1 .5 1.5 1.3 1.5 2.4V19H4v-3.2l4-1.3z"/><path d="M4 19v2h16.5v-2"/>',
  coin: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="5"/>',
  tool: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>',
  flask: '<path d="M9 3h6M10 3v5L5 18a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-10V3"/><path d="M7.5 14h9"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  phone: '<rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18h2"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  next: '<path d="M9 5l7 7-7 7"/>',
  check: '<path d="M5 12l5 5 9-10"/>',
  sound: '<path d="M11 5L6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>',
  mute: '<path d="M11 5L6 9H2v6h4l5 4z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>',
  chest: '<rect x="3" y="9" width="18" height="11" rx="1.5"/><path d="M3 9a9 5 0 0 1 18 0M3 13h18M11 12h2v3h-2z"/>',
  hourglass: '<path d="M6 3h12M6 21h12M7 3c0 5 5 6 5 9s-5 4-5 9M17 3c0 5-5 6-5 9s5 4 5 9"/>',
  dice: '<rect x="3" y="3" width="18" height="18" rx="4"/><circle cx="8.5" cy="8.5" r="1.2"/><circle cx="15.5" cy="15.5" r="1.2"/><circle cx="12" cy="12" r="1.2"/>',
  star: '<path d="M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6-5.4-3-5.4 3 1.2-6-4.5-4.2 6.1-.7z"/>',
  swap: '<path d="M7 7h12l-3-3M17 17H5l3 3"/>',
  door: '<path d="M6 21V4.5A1.5 1.5 0 0 1 7.5 3h9A1.5 1.5 0 0 1 18 4.5V21M3.5 21h17"/><circle cx="14.6" cy="12.5" r="1"/>',
};
function icon(name, size = 22, color = "currentColor", width = 2, label = "") {
  const aria = label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"';
  return `<svg class="ic" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="${width}" `
    + `stroke-linecap="round" stroke-linejoin="round" ${aria}>${ICON[name] || ""}</svg>`;
}

// ---- Body and Mind as pips ----
// ``lost``: how many of the empty hearts right after the full ones to draw cracked (Body just lost, on the result).
function hearts(n, of, size = 20, lost = 0) {
  let out = "";
  for (let i = 0; i < of; i++) {
    const cls = i < n ? "full" : i < n + lost ? "lost" : "empty";
    out += `<svg class="heart ${cls}" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.5s-7.6-4.6-9.4-9.2C1.2 7.7 3.5 4.5 7 4.5c2 0 3.6 1.1 5 3 1.4-1.9 3-3 5-3 3.5 0 5.8 3.2 4.4 6.8C19.6 15.9 12 20.5 12 20.5z"/>`
      + (cls === "lost" ? '<path class="crack" d="M12 7.5l-1.5 3 2.5 1.5-1.5 3.5"/>' : "") + "</svg>";
  }
  return out;
}
function gems(n, of, size = 18) {
  let out = "";
  for (let i = 0; i < of; i++) {
    out += `<svg class="gem ${i < n ? "full" : "empty"}" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true">`
      + '<path d="M7 3h10l4 6-9 12L3 9z"/><path class="facet" d="M3 9h18M9 3l3 6 3-6M12 9v12"/></svg>';
  }
  return out;
}

// ---- combat dice faces ----
const FACE = {
  skull: '<path d="M12 2.5a7.5 7.5 0 0 0-7.5 7.5v3.2l2 1.8v3.5h11V15l2-1.8V10A7.5 7.5 0 0 0 12 2.5z" fill="#1b1b1b"/>'
    + '<circle cx="9" cy="10.5" r="2" fill="#f4efe4"/><circle cx="15" cy="10.5" r="2" fill="#f4efe4"/>'
    + '<path d="M9 18.5v2M12 18.5v2M15 18.5v2" stroke="#1b1b1b" stroke-width="1.6"/>',
  white: '<path d="M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z" fill="#fff" stroke="#1b1b1b" stroke-width="1.8" stroke-linejoin="round"/>',
  black: '<path d="M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z" fill="#1b1b1b"/>',
};
const FACE_NAME = { skull: "Skull", white: "White shield", black: "Black shield" };
function faceSvg(face, size) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" role="img" aria-label="${FACE_NAME[face] || face}">${FACE[face] || ""}</svg>`;
}
// One die: ``mark`` rings it (a skull that lands, a shield that blocks); ``dim`` fades one that does nothing.
function die(face, size = 68, { mark = "", dim = false } = {}) {
  return `<span class="die${dim ? " dim" : ""}" style="--sz:${size}px${mark ? `;--mark:${mark}` : ""}">${faceSvg(face, Math.round(size * 0.58))}</span>`;
}

export { die, faceSvg, gems, hearts, heroArt, icon, medal, monsterArt, portraitBox, portraitId, zargonArt };
