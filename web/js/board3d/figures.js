// board3d/figures.js: the figures layer, rebuilt on every update: heroes, monsters and allies as 3D models (or
// picture standees and lettered stand-ins), their labels, the fallen remains, which way each faces (a hero by
// hand with R, else toward the nearest monster), and turning standees and models every frame. Split out of
// board3d.js (issue #77).

import * as THREE from "three";
import { K, reg } from "../layout.js";
import { camera, ctx, FACE_DEFAULT, facing, FIG_H, FIGURE_MODELS, FIGURE_VIEWS, figures, HERO, MAX_ANISOTROPY, MON, opt, S } from "./core.js";
import { canvasTex, cyl, M, rng } from "./materials.js";
import { models, piece, pieces } from "./models.js";
import { toppling, track } from "./anim.js";
import { monsterProxy, pickProxy, ringFor } from "./pick.js";
import { dress } from "./magic.js";
import { build } from "./board3d.js";

const loader = new THREE.TextureLoader();
const texCache = {};
function pictureTex(url) {
  if (!texCache[url]) {
    const t = loader.load(url, () => {});
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = MAX_ANISOTROPY;
    texCache[url] = t;
  }
  return texCache[url];
}
// A lettered stand-in picture: a round (or square, for allies) token on a post, drawn on a canvas.
function tokenTex(text, color, square, stroke) {
  const key = [text, color, square, stroke].join("|");
  if (!texCache[key]) texCache[key] = canvasTex(128, 192, (g, w, h) => {
    g.fillStyle = "#2a221d"; g.fillRect(w / 2 - 6, 90, 12, 100);
    g.fillStyle = color; g.strokeStyle = stroke || "#f2ebdb"; g.lineWidth = 7;
    g.beginPath();
    if (square) g.roundRect(14, 4, 100, 100, 16); else g.arc(64, 56, 52, 0, Math.PI * 2);
    g.fill(); g.stroke();
    g.fillStyle = "#fff"; g.font = "800 60px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(text, 64, 58);
  });
  return texCache[key];
}
const labelCache = new Map();
function labelSprite(name, pips) {
  const key = `${name || ""}|${pips ? `${pips[0]}/${pips[1]}` : ""}`;
  let mat = labelCache.get(key);
  if (!mat) {
    const c = document.createElement("canvas");
    c.width = 256; c.height = 64;
    const g = c.getContext("2d");
    g.font = "700 26px system-ui, sans-serif"; g.textAlign = "center";
    if (name) { g.lineWidth = 6; g.strokeStyle = "#14100e"; g.strokeText(name, 128, 28); g.fillStyle = "#f2ebdb"; g.fillText(name, 128, 28); }
    if (pips) for (let i = 0; i < pips[1]; i++) {
      g.fillStyle = i < pips[0] ? "#6fae6a" : "#4b3f3f";
      g.fillRect(128 - pips[1] * 9 + i * 18, 40, 14, 10);
    }
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    mat = new THREE.SpriteMaterial({ map: t, depthWrite: false });
    labelCache.set(key, mat);
  }
  const s = new THREE.Sprite(mat);
  s.scale.set(1.2, .3, 1);
  s.userData.shared = true;
  return s;
}

// A standee: a picture on an upright plane whose bottom edge stands on the floor, plus a dark base disc. The
// plane turns about y to face the camera every frame (in animate). Shadows follow the picture's outline.
function standee(x, z, tex, height, aspect, extra) {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  figures.add(g);
  const mat = new THREE.MeshStandardMaterial({ map: tex, alphaTest: .5, side: THREE.DoubleSide, roughness: .85,
    emissive: "#ffffff", emissiveMap: tex, emissiveIntensity: .28 });
  const geo = new THREE.PlaneGeometry(1, 1);
  geo.translate(0, .5, 0);
  const plane = new THREE.Mesh(geo, mat);
  plane.scale.set(height * aspect, height, 1);
  plane.rotation.order = "YXZ";             // turn to the camera first, then lean back (updateStandees)
  plane.castShadow = true;
  plane.customDepthMaterial = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking, map: tex, alphaTest: .5 });
  plane.userData.ownMat = true;
  g.add(plane);
  const base = cyl(M.base, .3, .03, 0, 0, 0, g, 24);
  base.castShadow = false;
  standees.push(Object.assign({ group: g, plane, mat, height }, extra));
  return g;
}

// Which model a monster uses: its own if its name has one (Ulag, the Witch Lord), else its type's.
function figureKey(m) {
  const named = m.name && m.name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  return named && models[named] ? named : m.t;
}

// Numbered circle badge sprite (1, 2, 3...) floating over duplicate unnamed monsters of the same type.
const numBadges = new Map();
function numBadgeSprite(n) {
  let mat = numBadges.get(n);
  if (!mat) {
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const g = c.getContext("2d");
    g.beginPath(); g.arc(64, 64, 52, 0, Math.PI * 2);
    g.fillStyle = "rgba(16, 13, 18, 0.92)";
    g.fill();
    g.lineWidth = 6;
    g.strokeStyle = "#f2e8d4";
    g.stroke();
    g.font = "800 66px system-ui, sans-serif";
    g.textAlign = "center"; g.textBaseline = "middle";
    g.fillStyle = "#ffffff";
    g.fillText(String(n), 64, 67);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
    numBadges.set(n, mat);
  }
  const s = new THREE.Sprite(mat);
  s.scale.set(.38, .38, 1);
  s.renderOrder = 6;
  return s;
}

// Map unnamed monsters of duplicated types to 1..N in deterministic id order.
function duplicateMonsterNumbers(list) {
  const byType = new Map();
  for (const m of list) {
    if (m.ghost || m.name) continue;
    if (!byType.has(m.t)) byType.set(m.t, []);
    byType.get(m.t).push(m);
  }
  const nums = new Map();
  for (const arr of byType.values()) {
    if (arr.length < 2) continue;
    arr.sort((a, b) => String(a.id).localeCompare(String(b.id)));
    arr.forEach((m, i) => nums.set(m.id, i + 1));
  }
  return nums;
}

function addFigures() {
  const held = ctx.held || {};
  // A killed monster stays standing until its burst plays (held.ghosts, from fx.js).
  const ghosts = Object.values(held.ghosts || {}).filter(g => !(S.monsters || {})[g.id])
    .map(g => ({ id: g.id, t: g.t, name: g.name, x: g.x, y: g.y, body: 0, maxBody: 1, ghost: true }));
  const mons = [...Object.values(S.monsters || {}), ...ghosts];
  const dupNums = duplicateMonsterNumbers(mons);
  for (const m0 of mons) {
    // A monster whose move has not played yet stays on its old square (held.moves, from fx.js).
    const hold = (held.moves || {})[m0.id];
    const m = hold ? { ...m0, x: hold[0], y: hold[1] } : m0;
    const mm = MON[m.t] || { abbr: "?" };
    const key = figureKey(m);
    const num = dupNums.get(m.id) || null;
    if (opt.fig === "model" && models[key]) {
      // A monster has no facing in game/state: it turns to the one it last fought, while that one stands next to
      // it, else to the nearest living hero.
      const g = modelFigure(key, m.x + .5, m.y + .5, null);
      g.getObjectByName("model").rotation.y = monsterFacing(m);
      dress(g, "m:" + m.id, m);
      track("m:" + m.id, g);
      if (m.ghost) continue;
      const mHp = m.hp ?? m.body, mMax = m.maxHp ?? m.maxBody ?? mHp;
      if (m.name || mMax > 1) {
        const l = labelSprite(m.name, mMax > 1 ? [mHp, mMax] : null);
        l.position.y = FIGURE_MODELS[key].height + .2; g.add(l);
      }
      if (num) {
        const b = numBadgeSprite(num);
        b.position.y = FIGURE_MODELS[key].height + .48;
        g.add(b);
      }
      monsterProxy(g, m, FIGURE_MODELS[key].height, num);
      continue;
    }
    const g = standee(m.x + .5, m.y + .5, tokenTex(mm.abbr || "?", m.statue ? "#6b6f74" : m.name ? "#1f4d2c" : "#2f6a3c", false, m.statue ? "#c9ced3" : "#0f2416"), .75, 128 / 192);
    dress(g, "m:" + m.id, m);
    track("m:" + m.id, g);
    if (m.ghost) continue;
    const mHp = m.hp ?? m.body, mMax = m.maxHp ?? m.maxBody ?? mHp;
    if (m.name || mMax > 1) { const l = labelSprite(m.name, mMax > 1 ? [mHp, mMax] : null); l.position.y = 1.0; g.add(l); }
    if (num) { const b = numBadgeSprite(num); b.position.y = 1.28; g.add(b); }
    monsterProxy(g, m, .9, num);
  }
  for (const a of Object.values(S.allies || {})) {
    if (a.alive === false) { fallenToken(a.x, a.y, a.color || "#8a6d1f"); continue; }
    if (opt.fig === "model" && models[a.id]) {
      const g = modelFigure(a.id, a.x + .5, a.y + .5, null);
      g.getObjectByName("model").rotation.y = towardNearestMonster(a.x, a.y, mons) ?? 0;
      track("a:" + a.id, g);
      const aHp = a.hp ?? a.body, aMax = a.maxHp ?? a.maxBody ?? aHp;
      const l = labelSprite(a.name, [aHp, aMax]); l.position.y = FIGURE_MODELS[a.id].height + .2; g.add(l);
      pickProxy(g, FIGURE_MODELS[a.id].height, { kind: "figure", label: `${a.name}: HP ${aHp}/${aMax}` });
      continue;
    }
    const g = standee(a.x + .5, a.y + .5, tokenTex(a.init || (a.name || "A")[0], a.color || "#8a6d1f", true), .75, 128 / 192);
    track("a:" + a.id, g);
    const aHp = a.hp ?? a.body, aMax = a.maxHp ?? a.maxBody ?? aHp;
    const l = labelSprite(a.name, [aHp, aMax]); l.position.y = 1.0; g.add(l);
    pickProxy(g, .9, { kind: "figure", label: `${a.name}: HP ${aHp}/${aMax}` });
  }
  const placed = {};
  for (const id of S.order || []) {
    const h = S.heroes[id], hm = HERO[id] || { color: "#888", init: "?" };
    if (!h || h.escaped) continue;          // left by the stairs (an escape quest): off the board
    if (!h.alive && toppling(id) && opt.fig === "model" && models[id]) {
      // Just fell: the model topples over (fall anim), then the remains take its place.
      track("h:" + id, modelFigure(id, h.x + .5, h.y + .5, null, QUARTER[facing[id] ?? FACE_DEFAULT]));
      continue;
    }
    if (!h.alive) { fallenToken(h.x, h.y, hm.color); continue; }
    const n = placed[K(h.x, h.y)] = (placed[K(h.x, h.y)] || 0) + 1;
    const off = [[0, 0], [.22, -.22], [-.22, .22], [.22, .22]][n - 1] || [0, 0];
    const x = h.x + .5 + off[0], z = h.y + .5 + off[1];
    let g;
    if (opt.fig === "model" && models[id]) {
      g = modelFigure(id, x, z, id, manual[id] ? null : towardNearestMonster(h.x, h.y, mons));
      dress(g, "h:" + id, h);                 // what its spells look like (magic.js), before anything else joins the model
      g.add(facingArrow());
    } else if (FIGURE_VIEWS[id]) {
      const views = Object.fromEntries(FIGURE_VIEWS[id].map(v => [v, pictureTex(`figures/${id}-${v}.png`)]));
      g = standee(x, z, views.front, FIG_H, .78, { id, views });
      dress(g, "h:" + id, h);
      g.add(facingArrow());
    } else {
      g = standee(x, z, tokenTex(hm.init, hm.color), .8, 128 / 192);
      dress(g, "h:" + id, h);
    }
    if (S.active === id) {
      const ring = new THREE.Mesh(ringFor(id), M.ring);
      ring.position.y = .015;
      ring.userData.shared = true;
      g.add(ring);
    }
    const hHp = h.hp ?? h.body, hMax = h.maxHp ?? h.maxBody ?? hHp;
    pickProxy(g, (FIGURE_MODELS[id] || { height: 1 }).height, { kind: "hero", id, label: `${hm.label || id}: HP ${hHp}/${hMax}` });
    track("h:" + id, g);
  }
}
// An arrow on the floor shows which way a figure faces (4-view pictures and models depend on it).
function facingArrow() {
  const arrow = new THREE.Mesh(new THREE.ConeGeometry(.09, .22, 3), M.ring);
  arrow.name = "facing";
  return arrow;
}
function placeArrow(group, f) { return placeArrowAt(group, QUARTER[f]); }
// The arrow for a facing given as a rotation about y (0 is south, as a model is made).
function placeArrowAt(group, a) {
  const arrow = group.getObjectByName("facing");
  arrow.position.set(Math.sin(a) * .45, .03, Math.cos(a) * .45);
  arrow.rotation.set(Math.PI / 2, 0, Math.PI - a);
  return arrow;
}
const QUARTER = [Math.PI, Math.PI / 2, 0, -Math.PI / 2];   // facing north, east, south, west as a rotation

// A model figure at world (x, z). With an id it is a hero: updateModels turns it to facing[id] every frame.
// aim: the rotation to face a monster (towardNearestMonster), or null to use facing[id].
function modelFigure(type, x, z, id, aim = null) {
  const g = new THREE.Group();
  g.position.set(x, 0, z);
  const m = models[type].clone();
  m.name = "model";
  g.add(m);
  figures.add(g);
  if (id) modelFigs.push({ group: g, id, aim });
  return g;
}
// A hero model turns to face the nearest monster in its own room (or corridor square's neighbours), else
// the nearest within three squares; null if there is none, and the hero keeps its facing. R turns a hero by
// hand and stops this for that hero (manual) until the page is reloaded.
const manual = {};
function towardNearestMonster(x, y, mons) {
  const room = reg(x, y);
  let best = null, bd = Infinity;
  for (const m of mons) {
    const d = (m.x - x) ** 2 + (m.y - y) ** 2;
    const ok = (room && reg(m.x, m.y) === room) || d <= 9;
    if (ok && d < bd) { bd = d; best = m; }
  }
  return best ? Math.atan2(best.x - x, best.y - y) : null;
}
// The model rotation (about y) that turns a figure on square (x, y) to the nearest living hero; south if none.
// Who each monster last fought (monster id -> {k: "h"|"a", id}), set by anim.js aim when a battle plays: it keeps
// facing that hero or ally while they stand next to it (Dave, 12 Dec 2026: a zombie beside two heroes faced the
// nearer one while it attacked the other).
const aims = {};
function foe(ref) {
  if (!ref) return null;
  const f = ref.k === "a" ? (S.allies || {})[ref.id] : (S.heroes || {})[ref.id];
  return f && f.alive !== false && f.x != null ? f : null;
}
function monsterFacing(m) {
  const f = foe(aims[m.id]);
  if (f && Math.max(Math.abs(f.x - m.x), Math.abs(f.y - m.y)) <= 1) return Math.atan2(f.x - m.x, f.y - m.y);
  return towardNearestHero(m.x, m.y);
}

function towardNearestHero(x, y) {
  let best = null, bd = Infinity;
  for (const h of Object.values(S.heroes || {})) {
    if (!h.alive) continue;
    const d = (h.x - x) ** 2 + (h.y - y) ** 2;
    if (d < bd) { bd = d; best = h; }
  }
  return best ? Math.atan2(best.x - x, best.y - y) : 0;   // a model faces +z (south) as made
}

const modelFigs = [];                       // {group, id}: model figures to turn to their facing every frame
const standees = [];                      // picture standees to turn every frame

function fallenToken(x, y, color) {
  if (pieces.remains) {
    const g = new THREE.Group();
    g.position.set(x + .5, 0, y + .5);
    g.rotation.y = rng(x * 31 + y)() * Math.PI * 2;
    g.add(piece("remains", .85, .3, .85, true));
    figures.add(g);
    return;
  }
  const m = new THREE.Mesh(new THREE.CylinderGeometry(.3, .3, .06, 24), new THREE.MeshStandardMaterial({ color, roughness: .7, transparent: true, opacity: .75 }));
  m.position.set(x + .5, .03, y + .5);
  m.rotation.z = .12;
  figures.add(m);
  const s = labelSprite("☠", null);
  s.position.set(x + .5, .35, y + .5);
  s.scale.set(.9, .22, 1);
  figures.add(s);
}

// Each frame: turn every standee to face the camera (about y only, so it stays upright) and, for 4-view
// figures, pick the picture from the camera's angle to the figure's facing.
// Standees also lean back by a third of the camera's elevation, so they do not go paper thin when seen from
// high up; their feet stay on the floor.
const camXZ = new THREE.Vector2();
// A model faces +z (south) as made; turn it to the monster it faces, else to its facing: north, east, south, west.
// True if one turned (its shadow turns too).
function updateModels() {
  let turned = false;
  for (const m of modelFigs) {
    const a = m.aim ?? QUARTER[facing[m.id] ?? FACE_DEFAULT], model = m.group.getObjectByName("model");
    if (model.rotation.y !== a) { model.rotation.y = a; turned = true; }
    placeArrowAt(m.group, a);
  }
  return turned;
}
// True if one turned to a camera that moved.
function updateStandees() {
  let turned = false;
  for (const s of standees) {
    const p = s.group.position;
    camXZ.set(camera.position.x - p.x, camera.position.z - p.z);
    const ry = Math.atan2(camXZ.x, camXZ.y);
    if (Math.abs(ry - (s.shadowRy ?? 9)) > .01) { s.shadowRy = ry; turned = true; }   // since its shadow was last drawn
    s.plane.rotation.y = ry;
    s.plane.rotation.x = -Math.atan2(camera.position.y, camXZ.length()) / 3;
    if (!s.views) continue;
    const f = facing[s.id] ?? FACE_DEFAULT;
    const fwd = [[0, -1], [1, 0], [0, 1], [-1, 0]][f];          // facing as a world (x, z) direction
    placeArrow(s.group, f).visible = opt.fig === "views4";
    let view = "front";
    if (opt.fig === "views4") {
      // The figure's left is up x forward = (fz, -fx) in (x, z). Front within 45 degrees of facing, back
      // within 45 degrees of behind, otherwise the side the camera is on.
      const len = camXZ.length() || 1, cx = camXZ.x / len, cz = camXZ.y / len;
      const ahead = cx * fwd[0] + cz * fwd[1], left = cx * fwd[1] - cz * fwd[0];
      view = ahead > Math.SQRT1_2 ? "front" : ahead < -Math.SQRT1_2 ? "back" : left > 0 ? "left" : "right";
    }
    const tex = s.views[view];
    if (s.mat.map !== tex) {
      s.mat.map = s.mat.emissiveMap = tex;
      s.plane.customDepthMaterial.map = tex;
      s.mat.needsUpdate = s.plane.customDepthMaterial.needsUpdate = true;
    }
    const img = tex.image;
    if (img && img.width) s.plane.scale.x = s.height * img.width / img.height;
    s.view = view;
  }
  return turned;
}

// Turn the hero whose turn it is a quarter turn clockwise (the party's first hero when no hero is active).
function turnActive() {
  const id = S && S.heroes && S.heroes[S.active] ? S.active : S && S.order && S.order[0];
  if (!id) return;
  // The first press after facing a monster keeps the quarter turn nearest that way, then turns from there.
  const fig = modelFigs.find(m => m.id === id);
  if (!manual[id] && fig && fig.aim != null) facing[id] = ((Math.round((Math.PI - fig.aim) / (Math.PI / 2)) % 4) + 4) % 4;
  facing[id] = ((facing[id] ?? FACE_DEFAULT) + 1) % 4;
  manual[id] = true;
  build(false);
}

export { addFigures, aims, figureKey, modelFigs, standees, towardNearestHero, turnActive, updateModels, updateStandees };
