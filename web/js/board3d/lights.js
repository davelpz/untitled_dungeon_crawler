// board3d/lights.js: the torchlight. buildDungeon (dungeon.js) gathers where torches burn (spots); assignLights
// hands them point lights from a pool that only grows, so a reveal never changes the number of lights (which would
// recompile every shader). The flicker is in board3d.js draw. Split out of board3d.js (issue #77).
// The light of spell fire (fireLight) is here too; particles.js moves it.
// Also the torch shadows (issue #135 step 5): the four torches that light the active hero most cast shadows, and every shadow
// map, the overhead light's too, is drawn again only when something that casts one has moved.

import * as THREE from "three";
import { controls, opt, pace, reducedMotion, S, scene, sun } from "./core.js";

let torches = [];                         // {light, base, phase, t0}: the lit torches, flickered by draw
// Where the torches burn ({x, y, z, color, base, dist, phase}), gathered by buildDungeon. Full graphics give every
// spot a light; light graphics only the LIGHT_NEAR nearest the camera's target, handed out again as the camera
// moves (draw). Either way the pool keeps the number of lights fixed, so nothing is recompiled on the way.
let spots = [], assignedAt = null;
const LIGHT_NEAR = 10;
function assignLights() {
  for (const t of torches) t.light.intensity = 0;
  lightsUsed = 0; torches = [];
  let list = spots;
  if (opt.gfx === "light") {
    const t = controls.target, d = sp => (sp.x - t.x) ** 2 + (sp.z - t.z) ** 2;
    list = [...spots].sort((a, b) => d(a) - d(b)).slice(0, LIGHT_NEAR);
    assignedAt = t.clone();
  }
  const gain = opt.gfx === "light" ? 1 : LIGHTING.full.torch;
  for (const c of casters) if (c.spot) c.spot = spots.find(sp => sameSpot(sp, c.spot)) || null;   // a rebuild made new ones
  for (const sp of list) {
    const c = casters.find(k => k.spot === sp);
    const l = c ? lightUp(c.light, sp.color, sp.base * gain, sp.dist) : poolLight(sp.color, sp.base * gain, sp.dist);
    if (!l) continue;                       // the pool is full: a caster further down the list still burns
    l.position.set(sp.x, sp.y, sp.z);
    torches.push({ light: l, base: sp.base * gain, phase: sp.phase, t0: sp.t0 || 0 });
  }
}
// How the dungeon is lit in each graphics mode (setGraphics, assignLights): `fill` the cool light from everywhere,
// `sun` the warm overhead light that casts the shadows, `torch` how much stronger the torches burn than their
// base. Full graphics (issue #58): dark, lit by the torches, with the glow (post.js) on the flames. Light graphics
// keep the even light they always had (no glow, and only the nearest torches are lit).
const LIGHTING = {
  full: { fill: 0.4, sun: 0.55, torch: 1.2 },    // Dave, 14 Dec: torches at 1.6 washed colours out to white
  light: { fill: 1.35, sun: 1.6, torch: 1 },
};

// Point lights come from a pool that only grows. three.js rebuilds every material's shader when the number of
// lights in the scene changes, which froze the picture for a moment on every reveal (a walking hero seemed to
// jump: playtest, 2 Dec 2026). Unused lights stay in the scene at intensity 0, so a reveal changes no count;
// the pool grows LIGHT_CHUNK at a time, a handful of times a quest at most. Over LIGHT_MAX, a torch is left out.
const LIGHT_CHUNK = 12, LIGHT_MAX = 72;
const lightPool = [];
let lightsUsed = 0;
function poolLight(color, intensity, distance) {
  if (lightsUsed >= lightPool.length) {
    if (lightPool.length >= LIGHT_MAX) return null;
    for (let i = 0; i < LIGHT_CHUNK; i++) {
      const l = new THREE.PointLight("#ffa24a", 0, 6, 1.6);
      scene.add(l);
      lightPool.push(l);
    }
  }
  return lightUp(lightPool[lightsUsed++], color, intensity, distance);
}
function lightUp(l, color, intensity, distance) {
  l.color.set(color); l.intensity = intensity; l.distance = distance; l.decay = 1.6;
  return l;
}

// The light a spell's fire throws on the room (issue #135 step 6), in full graphics: one lamp that is always in the
// scene, at intensity 0 between spells, so casting changes no light count. It casts no shadows: the fire moves every
// frame, and drawing every figure into its six shadow pictures each time is the costliest thing the board does.
const fireLight = new THREE.PointLight("#ff5a1e", 0, 7, 1.6);

// Before a dungeon rebuild: put every torch out and forget the spots (buildDungeon gathers them again).
function resetLights() {
  for (const t of torches) t.light.intensity = 0;
  lightsUsed = 0;
  torches = []; spots = [];
}
// Empty the pool, so it regrows to what the graphics mode needs (setGraphics).
function dropLights() {
  for (const l of lightPool) scene.remove(l);
  lightPool.length = 0; lightsUsed = 0; torches = [];
  if (opt.gfx === "light") scene.remove(fireLight); else scene.add(fireLight);
  for (const c of casters) {
    c.spot = c.next = null; c.light.intensity = 0;
    if (opt.gfx === "light") scene.remove(c.light); else scene.add(c.light);
  }
}

// ---------- Torch shadows (issue #135 step 5), full graphics only ----------
// Four lights of their own cast shadows, always four (two left the next room's torch shining through the wall, which
// washed the shadows out), so nothing is recompiled when they change torches: the torches
// that light the active hero's square most burn with these instead of a pool light, at the same place and strength, so only the
// shadows tell. On Zargon's turn they stay where the last hero was.
// size: pixels along each of the six sides of a torch's shadow map; strength: how dark a shadow is (1: none of that
// torch's light); fade: ms for a torch's shadows to come or go when the casters change torches; keep: how many times
// stronger on the hero another torch must be to take over, so a walking hero does not make them swap to and fro.
const SHADOWS = { size: 1024, strength: .9, fade: 350, keep: 1.25 };
const casters = [0, 1, 2, 3].map(() => {
  const light = new THREE.PointLight("#ffa24a", 0, 6, 1.6);
  light.castShadow = true;
  light.shadow.mapSize.set(SHADOWS.size, SHADOWS.size);
  light.shadow.camera.near = .1;            // a tall figure under the torch comes close to it
  light.shadow.bias = -.002;
  light.shadow.normalBias = .03;
  light.shadow.radius = 2.5;                // soft edges: a flame is no point
  light.shadow.intensity = 0;
  light.shadow.autoUpdate = false;
  return { light, spot: null, next: null };  // next: the torch it changes to once its shadows have faded
});
sun.shadow.autoUpdate = false;
const sameSpot = (a, b) => a.x === b.x && a.z === b.z;
let heroAt = null;                          // the square of the last active hero
// Pick the torches for the hero whose turn it is (board3d.js build, so on every update).
function aimShadows() {
  if (opt.gfx === "light") return;
  const h = S && S.active && S.heroes && S.heroes[S.active];
  if (h && h.x != null) heroAt = [h.x, h.y];
  if (!heroAt) return;
  // By light, not by distance alone: the nearest are often dim corridor torches, whose shadows hardly show beside the
  // strong light of the room next to them.
  const [hx, hy] = heroAt;
  const on = sp => sp.base / (1 + (sp.x - hx - .5) ** 2 + (sp.z - hy - .5) ** 2) * (casters.some(c => c.spot === sp) ? SHADOWS.keep : 1);
  // Not a hearth (noShadow): its light burns inside the fireplace, whose stones would shut it in.
  const want = spots.filter(sp => !sp.noShadow).map(sp => ({ sp, on: on(sp) })).sort((a, b) => b.on - a.on).slice(0, casters.length).map(w => w.sp);
  const free = want.filter(sp => !casters.some(c => c.spot === sp));
  for (const c of casters) c.next = want.includes(c.spot) ? c.spot : free.shift() || null;
}
// Each frame: fade the shadows of a caster that changes torches, change it, fade them in. True while that goes on.
let fadedAt = 0;
function stepShadows(now) {
  if (opt.gfx === "light") return false;
  const step = reducedMotion() ? 1 : Math.min(.1, (now - fadedAt) / pace(SHADOWS.fade));
  fadedAt = now;
  let busy = false, changed = false;
  for (const c of casters) {
    const sh = c.light.shadow, to = c.spot && c.next === c.spot ? SHADOWS.strength : 0;
    if (sh.intensity !== to) {
      sh.intensity = sh.intensity < to ? Math.min(to, sh.intensity + step) : Math.max(to, sh.intensity - step);
      busy = true;
    }
    if (sh.intensity === 0 && c.next !== c.spot) { c.spot = c.next; changed = busy = true; }
  }
  if (changed) { for (const c of casters) if (!c.spot) c.light.intensity = 0; assignLights(); staleShadows(); }
  return busy;
}
// Something that casts a shadow moved: draw the shadow maps again in the next frame. (The flicker moves nothing, so
// a still board draws none, which is most of the time: the figures are the costly part, about 75,000 triangles each.)
let shadowDraws = 0;                        // how often (b3d.stats, the tests)
function staleShadows() {
  shadowDraws++;
  sun.shadow.needsUpdate = true;
  for (const c of casters) if (c.spot) c.light.shadow.needsUpdate = true;
}
const shadowStats = () => ({ draws: shadowDraws, torches: casters.filter(c => c.spot).map(c => [c.spot.x, c.spot.z, +c.light.shadow.intensity.toFixed(2)]) });

export { aimShadows, assignedAt, assignLights, dropLights, fireLight, LIGHTING, lightPool, lightsUsed, resetLights, shadowStats, spots, staleShadows, stepShadows, torches };
