// board3d/reveal.js: reveals (phase 4, issue #25): the black veils that lift in a wave from the active hero over
// newly explored squares, when a revealed room's torch warms up, and the soft fog edges where explored floor meets
// unexplored floor. Split out of board3d.js (issue #77).

import * as THREE from "three";
import { H, inB, isVoid, isWallEdge, K, W } from "../layout.js";
import { dungeon, opt, pace, reducedMotion, S } from "./core.js";
import { canvasTex, unitBox } from "./materials.js";
import { effect } from "./anim.js";

let prevKnown = null, prevQuest = null, prevAll = false;
let fresh = null;                         // Map "x,y" -> when its veil starts lifting, for this build's new squares
let fogEdgeCount = 0;
// Veils made since the page loaded (debug.stats "veils"). The tests wait for it to rise: the veils themselves can come
// and go within one frame when the 3D view renders slowly, so a test looking for them while they are up may miss
// them (issue #166).
let veilsMade = 0;

// The squares explored now but not at the last build: none on the first build, a new quest, "Show whole map"
// switched, or when the explored set shrank (a restart). The time each starts to clear: a wave from the active
// hero (or the middle of what is new), slower for a big reveal.
function freshCells(isKnown) {
  const now = new Set();
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (!isVoid(x, y) && isKnown(x, y)) now.add(K(x, y));
  const quest = S.board && S.board.quest;
  const grew = prevKnown && prevQuest === quest && prevAll === opt.all && [...prevKnown].every(k => now.has(k));
  const added = grew ? [...now].filter(k => !prevKnown.has(k)) : [];
  prevKnown = now; prevQuest = quest; prevAll = opt.all;
  if (!added.length || reducedMotion()) return null;
  const h = (S.heroes || {})[S.active] || Object.values(S.heroes || {}).find(x => x.alive);
  const pts = added.map(k => k.split(",").map(Number));
  const ox = h ? h.x : pts.reduce((a, p) => a + p[0], 0) / pts.length, oy = h ? h.y : pts.reduce((a, p) => a + p[1], 0) / pts.length;
  const big = added.length > 40, step = pace(big ? 30 : 45), t0 = performance.now();
  const out = new Map();
  for (const [x, y] of pts) out.set(K(x, y), t0 + Math.hypot(x - ox, y - oy) * step);
  out.big = big;
  return out;
}
// buildDungeon: the new squares of this build (freshCells), kept for warmAt.
function noteReveal(isKnown) { fresh = freshCells(isKnown); return fresh; }
// When the torch at (x, z) should start warming up: as its square's veil lifts, or 0 (already lit).
function warmAt(x, z) { return (fresh && fresh.get(K(Math.floor(x), Math.floor(z)))) || 0; }

// A black veil over each new square that fades away from its start time (shared box geometry, own material).
function liftVeils(cells) {
  const dur = pace(cells.big ? 700 : 450), start = performance.now();
  let last = start;
  for (const t of cells.values()) last = Math.max(last, t);
  for (const [k, t] of cells) {
    const [x, y] = k.split(",").map(Number);
    const mat = new THREE.MeshBasicMaterial({ color: "#060504", transparent: true, opacity: 1, depthWrite: false });
    const v = new THREE.Mesh(unitBox, mat);
    v.scale.set(1.02, 1.5, 1.02);
    v.position.set(x + .5, .74, y + .5);
    v.renderOrder = 6;
    v.userData.shared = true;             // unitBox is shared: the effect cleanup must not dispose it
    const delay = t - start, total = delay + dur;
    effect(v, total, k => { const ms = k * total; mat.opacity = ms < delay ? 1 : Math.max(0, 1 - (ms - delay) / dur); });
    veilsMade++;
  }
}

// The soft edge of the dark: on an explored square, the half next to unexplored open floor (not rock, no wall or
// door between) shades off into black. Nothing beyond the edge is drawn.
const fogTex = canvasTex(4, 64, (g, w, h) => {
  const gr = g.createLinearGradient(0, h, 0, 0);
  gr.addColorStop(0, "rgba(0,0,0,0)"); gr.addColorStop(1, "rgba(0,0,0,0.9)");
  g.fillStyle = gr; g.fillRect(0, 0, w, h);
});
const fogMat = new THREE.MeshBasicMaterial({ map: fogTex, color: "#000000", transparent: true, depthWrite: false });
const fogGeo = new THREE.PlaneGeometry(1, .5).rotateX(-Math.PI / 2);       // dark along its -z edge
function fogEdges(isKnown, isRock) {
  fogEdgeCount = 0;
  const sides = [[0, -1, "H", 0, 0, 0], [0, 1, "H", 0, 1, Math.PI], [-1, 0, "V", 0, 0, Math.PI / 2], [1, 0, "V", 1, 0, -Math.PI / 2]];
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (isVoid(x, y) || !isKnown(x, y) || isRock(x, y)) continue;
    for (const [dx, dy, d, ex, ey, rot] of sides) {
      const ux = x + dx, uy = y + dy;
      if (!inB(ux, uy) || isVoid(ux, uy) || isKnown(ux, uy) || isRock(ux, uy) || isWallEdge(d, x + ex, y + ey)) continue;
      const m = new THREE.Mesh(fogGeo, fogMat);
      m.position.set(x + .5 + dx * .25, .014, y + .5 + dy * .25);
      m.rotation.y = rot;
      m.renderOrder = 1;
      m.userData.shared = true;
      dungeon.add(m);
      fogEdgeCount++;
    }
  }
}

export { fogEdgeCount, fogEdges, liftVeils, noteReveal, veilsMade, warmAt };
