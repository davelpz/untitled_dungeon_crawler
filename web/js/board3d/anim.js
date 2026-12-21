// board3d/anim.js: animation (phase 5, issue #26): figures gliding or hopping to a new square, Zargon's monsters
// along their recorded routes, heroes toppling and rising, and the combat effects fx.js fires (lunge, bolt, ring,
// red glow, floating number, burst). Durations go through the page's pace; prefers-reduced-motion turns the
// movement off. Split out of board3d.js (issue #77).

import * as THREE from "three";
import { FIGURE_MODELS, pace, reducedMotion, S, scene, wake } from "./core.js";
import { disposeObject, M } from "./materials.js";
import { models } from "./models.js";
import { aims, figureKey, towardNearestHero } from "./figures.js";
import { proxyMat } from "./pick.js";
import { build } from "./board3d.js";

const anims = new Map();                  // figure key ("h:barbarian", "m:or1", "a:ragnar") -> a moving figure
const figGroups = new Map();                // figure key -> its group in the last build
const lastPos = new Map();                // figure key -> where it was drawn last time (world x, z)
const effects = [];                       // short-lived meshes: {obj, t0, dur, step(k, obj)}
// Effects started since the page loaded (debug.stats "effectsMade"). A test waits for it to rise rather than looking
// for an effect while it plays: one slow frame of software rendering can start and finish a short one (issue #166).
let effectsMade = 0;
const falls = new Map();                  // hero id -> when they fell (the topple plays for a while)
let prevAlive = null;

// A figure group from this build, with the spot it stands on (anims move it from there and back).
function track(key, g) {
  g.userData.base = g.position.clone();
  const m = g.getObjectByName("model");
  g.userData.rot0 = m ? m.rotation.y : 0;
  figGroups.set(key, g);
}
const toppling = id => falls.has(id) && performance.now() - falls.get(id) < pace(1300);

// A moving figure: through points pts at an even speed (cum: the distance walked at each point).
const STEP_MS = 145;                      // per square, about the board's own step (STEP_PAUSE in js/board/turn.js
                                          // and the trip to the server), so a walking hero keeps up, not behind
function moving(kind, pts, msPerSquare, extra = {}) {
  const cum = [0];
  for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  const total = cum[cum.length - 1] || 1;
  return { kind, pts, cum, total, t0: performance.now(), dur: Math.max(pace(90), pace(msPerSquare) * total), lift: 0, ...extra };
}
// Where it is now, with a hop's lift (k: how far through, u: how far through this leg).
function animPoint(a, now) {
  const k = Math.min(1, Math.max(0, (now - a.t0) / a.dur)), d = k * a.total;
  let i = 0;
  while (i < a.pts.length - 2 && a.cum[i + 1] < d) i++;
  const leg = (a.cum[i + 1] - a.cum[i]) || 1, u = Math.min(1, (d - a.cum[i]) / leg);
  const [x0, z0] = a.pts[i], [x1, z1] = a.pts[i + 1];
  return { x: x0 + (x1 - x0) * u, z: z0 + (z1 - z0) * u, k, dx: x1 - x0, dz: z1 - z0, u };
}

// After a build: every figure that stands somewhere new since the last build glides there (one square) or hops
// (a jump of more than a square, such as a move taken back). A glide still under way carries on from where the
// figure is, through the square it was heading for (no corner cutting); a route from Zargon's turn is kept.
function startGlides() {
  const now = performance.now();
  for (const [key, g] of figGroups) {
    const to = [g.userData.base.x, g.userData.base.z], from = lastPos.get(key);
    lastPos.set(key, to);
    const a = anims.get(key);
    if (a && (a.kind === "route" || a.kind === "fall" || a.kind === "rise" || a.kind === "emerge" || a.kind === "sink") && now - a.t0 < a.dur) continue;
    if (!from || reducedMotion() || Math.hypot(to[0] - from[0], to[1] - from[1]) < .01) continue;
    const at = a && now - a.t0 < a.dur && a.pts ? animPoint(a, now) : null;
    const start = at ? [at.x, at.z] : from;
    if (Math.hypot(to[0] - from[0], to[1] - from[1]) > 1.05) {
      anims.set(key, moving("hop", [start, to], 0, { dur: pace(420), lift: .55 }));
    } else {
      const behind = at && Math.hypot(at.x - from[0], at.z - from[1]) > .01;
      anims.set(key, moving("glide", behind ? [start, from, to] : [from, to], STEP_MS));
    }
  }
  for (const key of [...lastPos.keys()]) if (!figGroups.has(key)) lastPos.delete(key);
}

// Heroes who fell or rose since the last update (compared like js/board/fx.js checkHeroFx).
function checkFalls() {
  const now = {};
  for (const [id, h] of Object.entries((S && S.heroes) || {})) now[id] = !!h.alive;
  if (prevAlive && !reducedMotion()) for (const id of Object.keys(now)) {
    if (prevAlive[id] === true && now[id] === false && !S.heroes[id].escaped) {
      falls.set(id, performance.now());
      anims.set("h:" + id, { kind: "fall", t0: performance.now(), dur: pace(1300) });
      setTimeout(() => build(false), pace(1300) + 50);          // then the remains
    } else if (prevAlive[id] === false && now[id] === true) {
      falls.delete(id);
      anims.set("h:" + id, { kind: "rise", t0: performance.now(), dur: pace(900) });
      const h = S.heroes[id];
      setTimeout(() => flash(h.x, h.y, "#5fbf73"), 0);
    }
  }
  prevAlive = now;
}

// Each frame: move every animated figure (after updateModels, so a moving model faces the way it goes).
function applyAnims(now) {
  for (const [key, a] of anims) {
    const g = figGroups.get(key), k = (now - a.t0) / a.dur;
    if (k >= 1 || !g) {
      if (g) { g.position.copy(g.userData.base); g.rotation.set(0, 0, 0); const m = g.getObjectByName("model"); if (m && key[0] !== "h") m.rotation.y = g.userData.rot0; }
      if (k >= 1) anims.delete(key);
      continue;
    }
    const base = g.userData.base, model = g.getObjectByName("model");
    if (a.kind === "lunge") {
      const o = Math.sin(Math.PI * k) * .38;
      g.position.set(base.x + a.dir[0] * o, 0, base.z + a.dir[1] * o);
    } else if (a.kind === "fall") {
      const e = Math.min(1, k * 1.6);
      g.rotation.x = -Math.PI / 2 * e * e;                       // tips over, faster as it goes
      g.position.set(base.x, -.05 * e, base.z);
    } else if (a.kind === "emerge") {
      g.position.set(base.x, -DEEP * (1 - k) * (1 - k), base.z);
    } else if (a.kind === "sink") {                              // the smoke gathers first; then it stays down until it is taken away
      const e = Math.min(1, Math.max(0, (k - .3) / .42));
      g.position.set(base.x, -DEEP * e * e, base.z);
    } else if (a.kind === "rise") {
      g.rotation.x = -Math.PI / 2 * (1 - k) * (1 - k);
    } else {
      const p = animPoint(a, now);
      const bob = a.lift ? Math.sin(Math.PI * p.k) * a.lift : Math.abs(Math.sin(Math.PI * p.u)) * .05;
      g.position.set(p.x, bob, p.z);
      if (model && (p.dx || p.dz)) model.rotation.y = Math.atan2(p.dx, p.dz);
    }
  }
  for (let i = effects.length - 1; i >= 0; i--) {
    const e = effects[i], k = (now - e.t0) / e.dur;
    if (k >= 1) { if (e.end) e.end(); scene.remove(e.obj); disposeObject(e.obj); effects.splice(i, 1); continue; }
    e.step(Math.max(0, k), e.obj);
  }
  return anims.size > 0 || effects.length > 0;
}
// end (optional) runs once when the effect is over, to put back whatever it changed.
// Returns its entry: setting the entry's dur to 0 ends it at the next frame.
function effect(obj, dur, step, end) {
  const e = { obj, t0: performance.now(), dur, step, end };
  scene.add(obj); effects.push(e); wake();
  effectsMade++;
  return e;
}

// ---- The combat effects (fx.js calls these through the page, at the same moments as its 2D ones) ----
// A monster in a battle turns to the one it fights, attacker or defender, at once and for as long as they stay
// next to it (figures.js aims). Heroes keep the facing the player gave them.
function aim(a, d) {
  if (!a || !d) return;
  for (const [m, o] of [[a, d], [d, a]]) {
    if (m.k !== "m" || o.k === "m") continue;
    aims[m.id] = { k: o.k, id: o.id };
    const g = figGroups.get("m:" + m.id), model = g && g.getObjectByName("model");
    if (!model) continue;
    model.rotation.y = g.userData.rot0 = Math.atan2(o.x - m.x, o.y - m.y);
    wake();
  }
}
// A summoned monster climbs out of the floor, or one that escapes sinks into it (smoke.js has the smoke round it).
// emerge may be called just before the monster's first build; sink lasts longer than the fall itself (dur * .72), so
// the figure is still down when the board takes it away.
const DEEP = 1.7;                            // far enough for the tallest figure and the name over it
function climb(kind, key, dur) {
  if (reducedMotion()) return;
  anims.set(key, { kind, t0: performance.now(), dur });
  wake();
}
const rise = w => climb("emerge", refKey(w), 1100);
const sink = (id, dur) => climb("sink", "m:" + id, dur);
const refKey = w => (w.k === "h" ? "h:" : w.k === "a" ? "a:" : "m:") + w.id;
// The attacker steps toward the defender and back (a shot or a throw has no lunge: see shot).
function lunge(a, d) {
  aim(a, d);
  if (!a || !d || a.ranged || reducedMotion()) return;
  const dx = d.x - a.x, dy = d.y - a.y, len = Math.hypot(dx, dy) || 1;
  anims.set(refKey(a), { kind: "lunge", dir: [dx / len, dy / len], t0: performance.now(), dur: pace(520) });
  wake();
}
// A bolt or a thrown blade flies from the attacker to the defender.
function shot(a, d) {
  aim(a, d);
  if (!a || !d) return;
  const from = new THREE.Vector3(a.x + .5, .7, a.y + .5), to = new THREE.Vector3(d.x + .5, .6, d.y + .5);
  const bolt = new THREE.Mesh(new THREE.BoxGeometry(.04, .04, .42), new THREE.MeshBasicMaterial({ color: "#f4e2b0" }));
  bolt.userData.ownMat = true;
  bolt.lookAt(to.clone().sub(from));
  effect(bolt, pace(320), k => bolt.position.lerpVectors(from, to, k));
}
// A ring on the floor that grows and fades (red hit, green block, gold kill).
function flash(x, y, color) {
  const mat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 1, depthWrite: false, side: THREE.DoubleSide });
  const ring = new THREE.Mesh(new THREE.RingGeometry(.28, .42, 40).rotateX(-Math.PI / 2), mat);
  ring.userData.ownMat = true;
  ring.position.set(x + .5, .05, y + .5);
  ring.renderOrder = 4;
  effect(ring, pace(700), k => { ring.scale.setScalar(1 + k * .9); mat.opacity = 1 - k; });
  if (color === "#e0483f") tint(x, y);         // a red ring is a hit: the figure glows red too
}
// The figure on square (x, y) glows red for a moment (issue #59: a hit should show on the figure itself, not only
// on the floor). Models share their materials between copies, so the glowing one gets its own copies for the
// flash, and its own are put back and the copies thrown away when it ends.
function tint(x, y, color = "#ff2a1a") {
  let g = null;
  for (const fg of figGroups.values()) if (Math.abs(fg.userData.base.x - x - .5) < .1 && Math.abs(fg.userData.base.z - y - .5) < .1) g = fg;
  if (!g) return;
  const red = new THREE.Color(color), swaps = [];
  g.traverse(o => {
    if (!o.isMesh || !o.material || Array.isArray(o.material) || o.material === proxyMat || !o.visible) return;
    const own = o.material.clone();
    swaps.push({ o, old: o.material, own, c0: own.color ? own.color.clone() : null, e0: own.emissive ? own.emissive.clone() : null });
    o.material = own;
  });
  if (!swaps.length) return;
  const carrier = new THREE.Object3D();
  effect(carrier, pace(520), k => {
    const s = (1 - k) * (1 - k);
    for (const w of swaps) {
      if (w.e0) w.own.emissive.copy(w.e0).lerp(red, s * .85);
      else if (w.c0) w.own.color.copy(w.c0).lerp(red, s * .6);
    }
  }, () => { for (const w of swaps) { if (w.o.material === w.own) w.o.material = w.old; w.own.dispose(); } });
}
// A number or word that floats up from the figure and fades ("-2", "BLOCKED", "MISS").
function float(x, y, text, color) {
  const c = document.createElement("canvas");
  c.width = 256; c.height = 96;
  const g = c.getContext("2d");
  g.font = "800 64px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
  const wide = g.measureText(text).width;
  if (wide > 240) g.font = `800 ${Math.floor(64 * 240 / wide)}px system-ui, sans-serif`;      // "MISSES A TURN": made to fit
  g.lineWidth = 10; g.strokeStyle = "#14100e"; g.strokeText(text, 128, 48); g.fillStyle = color; g.fillText(text, 128, 48);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  const mat = new THREE.SpriteMaterial({ map: t, depthTest: false, transparent: true });
  const sp = new THREE.Sprite(mat);
  sp.scale.set(1.1, .41, 1);
  sp.renderOrder = 5;
  sp.userData.shared = true;
  sp.userData.ownMat = true;
  sp.userData.ownTex = true;
  effect(sp, pace(1500), k => { sp.position.set(x + .5, 1.35 + k * .7, y + .5); mat.opacity = k < .7 ? 1 : 1 - (k - .7) / .3; });
}
const BURST_GEO = new THREE.BoxGeometry(.07, .07, .07);
const BURST_MAT = new THREE.MeshStandardMaterial({ color: "#5a4a40", roughness: .8 });
// A slain monster: its model sinks and tips into the floor while fragments fly out.
function burst(w) {
  if (!w) return;
  const key = figureKey(w), g = new THREE.Group();
  g.position.set(w.x + .5, 0, w.y + .5);
  if (models[key]) { const m = models[key].clone(); m.rotation.y = towardNearestHero(w.x, w.y); g.add(m); }
  const h = (FIGURE_MODELS[key] || { height: 1 }).height;
  effect(g, pace(1000), k => { const e = k * k; g.position.y = -h * .9 * e; g.rotation.z = .5 * e; });
  for (let i = 0; i < 14; i++) {
    const a = i / 14 * Math.PI * 2 + Math.random() * .4, sp = .9 + Math.random() * .9, up = 1.2 + Math.random() * 1.2;
    const f = new THREE.Mesh(BURST_GEO, i % 3 ? BURST_MAT : M.ring);
    f.userData.shared = true;
    effect(f, pace(900), k => {
      const t = k * .9;
      f.position.set(w.x + .5 + Math.cos(a) * sp * t, Math.max(.04, .5 + up * t - 3.2 * t * t), w.y + .5 + Math.sin(a) * sp * t);
      f.rotation.set(t * 9, t * 7, 0);
    });
  }
}
// A monster's move on Zargon's turn: along the recorded route (a hop if there is none). Returns how long it takes.
function move(e) {
  if (!e || !e.a || reducedMotion()) return 0;
  const pts = (e.path || [[e.a.x, e.a.y], e.to]).map(([x, y]) => [x + .5, y + .5]);
  const route = !!e.path && pts.length > 1;
  const a = route ? moving("route", pts, 150) : moving("hop", pts, 0, { dur: pace(420), lift: .55 });
  anims.set("m:" + e.a.id, a);
  const dur = a.dur;
  lastPos.set("m:" + e.a.id, [pts[pts.length - 1][0], pts[pts.length - 1][1]]);
  wake();
  return dur;
}

export { aim, anims, applyAnims, burst, checkFalls, effect, effects, effectsMade, figGroups, flash, float, lunge, move, rise, shot, sink, startGlides, toppling, track };
