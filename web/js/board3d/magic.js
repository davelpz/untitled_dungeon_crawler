// board3d/magic.js: the spells that last (issue #146): Tempest, Sleep, Rock Skin, Courage, the
// three for one move: Swift Wind, Veil of Mist and Pass Through Rock, and how Zargon's grip on a hero looks (dread.js has
// those spells' own effects). Each has two parts: a
// short effect when it is cast, then a quiet look that stays on the figure until the spell ends, so the table can see
// who is asleep or protected.
//
// What it owns: those cast effects (castSpell), the looks (dress puts them on a figure as figures.js builds it) and what
// is seen when one ends (endLooks: Rock Skin cracks off). What it does not own: the fire and healing spells and the
// particle pools (particles.js), when a spell plays (js/board/fx.js), or whether a figure is under a spell: a look is
// drawn only from what game/state says about that figure (its `effects`, a monster's `skipRound`), so it starts and
// ends with the spell and nothing here decides anything.
//
// Cost: the looks that are only a material or a still whirlwind are drawn everywhere. What moves around a figure all the
// time (mist, glints, dust) keeps the frame loop running, so light graphics and reduced motion go without it.

import * as THREE from "three";
import { abs, dot, materialColor, mix, mx_noise_float, positionGeometry, smoothstep, vec3, vec4 } from "three/tsl";
import { isWallEdge } from "../layout.js";
import { opt, reducedMotion, renderer, S, wake } from "./core.js";
import { canvasTex, rng } from "./materials.js";
import { effect, figGroups } from "./anim.js";
import { blaze, emit, emitFor, LAMP_Y, rnd } from "./particles.js";
import { fireLight } from "./lights.js";
import { DREAD_DRIFT, prop } from "./dread.js";

const TURN = Math.PI * 2;
// The colours of a hero's spell and of a monster's: the same spell from Zargon's side looks sicklier.
const MIST = { hero: [.3, .42, .85], dread: [.36, .55, .22] };
const WIND = { hero: "#a9a08c", dread: "#7f9a58" };
const DUST = { hero: [.5, .45, .36], dread: [.36, .44, .22] };
const side = dread => (dread ? "dread" : "hero");

// ---------- The whirlwind (Tempest) ----------
// A funnel with wisps of wind painted on it; turning it makes them swirl. The wisps run over the picture's left and
// right edges, which meet at the back of the funnel, so there is no seam.
const windTex = canvasTex(256, 256, (g, w, h) => {
  const r = rng(21);
  g.lineCap = "round";
  for (let i = 0; i < 46; i++) {
    const y = h * (.04 + .92 * r()), long = w * (.25 + .5 * r()), x = w * r(), rise = h * (.04 + .1 * r());
    g.strokeStyle = `rgba(255,255,255,${(.12 + .4 * r()).toFixed(2)})`;
    g.lineWidth = 1.5 + r() * 7;
    for (const dx of [-w, 0, w]) {
      g.beginPath(); g.moveTo(x + dx, y);
      g.quadraticCurveTo(x + dx + long / 2, y - rise * .2, x + dx + long, y - rise);
      g.stroke();
    }
  }
  // Thin out towards the foot and the rim, so it has no hard edge.
  g.globalCompositeOperation = "destination-in";
  const fade = g.createLinearGradient(0, 0, 0, h);
  fade.addColorStop(0, "rgba(0,0,0,0)"); fade.addColorStop(.25, "rgba(0,0,0,1)");
  fade.addColorStop(.85, "rgba(0,0,0,1)"); fade.addColorStop(1, "rgba(0,0,0,.2)");
  g.fillStyle = fade; g.fillRect(0, 0, w, h);
});
const FUNNEL_H = 1.2;
const funnelR = y => .13 + .34 * (y / FUNNEL_H) ** 1.5;             // its radius at height y
const funnelGeo = new THREE.LatheGeometry(
  Array.from({ length: 13 }, (_, i) => { const y = i / 12 * FUNNEL_H; return new THREE.Vector2(funnelR(y), y); }), 32);
// Two funnels, one inside the other, turning at different speeds. spin(angle) turns them, fade(0 to 1) thins them.
function whirlwind(dread, strength) {
  const g = new THREE.Group();
  const layers = [[1, 1], [.72, -1.55]].map(([wide, speed]) => {
    const mat = new THREE.MeshBasicMaterial({ map: windTex, color: WIND[side(dread)], transparent: true, opacity: strength,
      depthWrite: false, side: THREE.DoubleSide });
    const m = new THREE.Mesh(funnelGeo, mat);
    m.scale.set(wide, 1, wide);
    m.renderOrder = 2;
    m.userData.shared = true;                // the geometry is everybody's: clear() and effect() must not free it
    g.add(m);
    return { m, mat, speed };
  });
  return { g, spin: a => { for (const l of layers) l.m.rotation.y = -a * Math.abs(l.speed); },
    fade: k => { for (const l of layers) l.mat.opacity = strength * k; } };
}
// A speck of dust carried round the whirlwind at (x, z).
function windDust(x, z, dread, speed) {
  const y = rnd(.04, 1), a = Math.random() * TURN, r = funnelR(y) + rnd(.02, .14);
  emit("smoke", x + Math.cos(a) * r, y, z + Math.sin(a) * r, 0, rnd(.1, .5), 0, rnd(.5, 1), .05, .09, ...DUST[side(dread)], .7, 0, 0, 0, speed, x, z);
}
function tempest(x, z, dread) {
  const dur = 2.6, w = whirlwind(dread, .75);
  w.g.position.set(x, 0, z);
  effect(w.g, dur * 1000, k => {
    const s = k * dur, grown = Math.min(1, s / .6), gone = Math.min(1, (dur - s) / .7);
    w.g.scale.set(.5 + .7 * grown, .2 + .95 * grown, .5 + .7 * grown);
    w.spin(s * 11);
    w.fade(grown * gone);
  });
  emitFor(dur - .5, 110, n => { for (let i = 0; i < n; i++) windDust(x, z, dread, 8); });
  wake(dur * 1000 + 800);
  return 1800;
}

// ---------- Sleep ----------
// Mist gathers over the figure and sinks down around it, with a few glints in it.
function sleep(x, z, dread) {
  const dur = 1.5, [r, g, b] = MIST[side(dread)];
  emitFor(dur, 75, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TURN, d = rnd(.05, .42);
      emit("smoke", x + Math.cos(a) * d, rnd(1.15, 1.6), z + Math.sin(a) * d, rnd(-.05, .05), rnd(-.85, -.5), rnd(-.05, .05),
           rnd(1.3, 2), .55, 1.15, r, g, b, .17, 0, .25, 0, rnd(.3, .9), x, z);
      if (i % 3 === 0) emit("glow", x + Math.cos(a) * d, rnd(1, 1.6), z + Math.sin(a) * d, 0, rnd(-.6, -.3), 0, rnd(1, 1.6),
                            .03, .015, r * 3, g * 3, b * 3, .8, 0, .1, 0, 1, x, z);
    }
  });
  wake(dur * 1000 + 2000);
  return 2000;
}

// ---------- Rock Skin ----------
// Chips of stone: `n` small rocks moved by `at(i, seconds, out)`, which sets out.position and out.scale for chip i.
const chipGeo = new THREE.DodecahedronGeometry(.032, 0).scale(1.25, .7, 1);      // flat chips, not pebbles
const chipMat = new THREE.MeshStandardMaterial({ color: "#c2bbae", roughness: .95, flatShading: true });
function chips(n, dur, at) {
  const mesh = new THREE.InstancedMesh(chipGeo, chipMat, n), one = new THREE.Object3D();
  mesh.frustumCulled = false;                 // its bounds are those of one chip at the origin
  mesh.userData.shared = true;
  const place = s => {
    for (let i = 0; i < n; i++) { at(i, s, one); one.updateMatrix(); mesh.setMatrixAt(i, one.matrix); }
    mesh.instanceMatrix.needsUpdate = true;
  };
  place(0);
  effect(mesh, dur * 1000, k => place(k * dur), () => mesh.dispose());
}
// Stones break out of the floor around the hero and close on them.
function rockSkin(x, z) {
  const N = 90, set = Array.from({ length: N }, (_, i) => ({ a: rnd(0, TURN), far: rnd(.45, .85), y: .08 + .85 * (i + Math.random()) / N, near: rnd(.14, .24),
    wait: .15 + .75 * i / N, size: rnd(.6, 1.5), turn: rnd(-6, 6) }));      // from the feet up
  const FLY = .5, dur = 1.9;
  chips(N, dur, (i, s, o) => {
    const c = set[i], k = Math.min(1, Math.max(0, (s - c.wait) / FLY)), e = k * k * (3 - 2 * k);
    const r = c.far + (c.near - c.far) * e, a = c.a + e * 1.2;
    o.position.set(x + Math.cos(a) * r, .02 + (c.y - .02) * e + Math.sin(Math.PI * k) * .18, z + Math.sin(a) * r);
    o.rotation.set(c.turn * k, a, c.turn * k * .7);
    o.scale.setScalar(c.size * Math.min(1, s / .12) * Math.min(1, Math.max(.001, (dur - s) / .35)));
  });
  emitFor(1.2, 34, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TURN, d = rnd(.3, .6);
      emit("smoke", x + Math.cos(a) * d, rnd(.03, .15), z + Math.sin(a) * d, 0, rnd(.1, .35), 0, rnd(.7, 1.2), .25, .7, .2, .18, .15, .3, 0, .8);
    }
  });
  wake(dur * 1000 + 800);
  return 1450;                                // the last stone is home: the hero is grey from here on
}
// The spell breaks: the stone bursts off the hero and falls to the floor.
function crackOff(x, z) {
  const N = 80, dur = 1.3;
  const set = Array.from({ length: N }, () => ({ a: rnd(0, TURN), y: rnd(.15, .95), out: rnd(.5, 1.5), up: rnd(.2, 1.4), size: rnd(.6, 1.5), turn: rnd(-9, 9) }));
  chips(N, dur, (i, s, o) => {
    const c = set[i], r = .18 + c.out * Math.min(s, .7);
    o.position.set(x + Math.cos(c.a) * r, Math.max(.03, c.y + c.up * s - 4.5 * s * s), z + Math.sin(c.a) * r);
    o.rotation.set(c.turn * Math.min(s, .7), c.a, 0);
    o.scale.setScalar(c.size * Math.min(1, Math.max(.001, (dur - s) / .4)));
  });
  for (let i = 0; i < 18; i++) {
    const a = Math.random() * TURN;
    emit("smoke", x + Math.cos(a) * .15, rnd(.2, .9), z + Math.sin(a) * .15, Math.cos(a) * .5, rnd(0, .2), Math.sin(a) * .5, rnd(.6, 1.1), .3, .8, .2, .18, .15, .35, .1, 1.5);
  }
  wake(dur * 1000 + 300);
}

// ---------- Courage ----------
// A flare of gold rises round the hero from the floor, with its own light on the room. Gold and nothing redder: as
// golden red with rising embers it read as fire (Dave, 16 Dec 2026), so nothing here cools to red either.
const VALOUR = [1.3, .74, .1], GLINT = [1.9, 1.12, .16];       // much brighter or paler and they clip to plain white
function courage(x, z) {
  const dur = 1.1;
  fireLight.position.set(x, LAMP_Y, z);
  blaze(dur + .7, s => 13 * Math.min(1, s / .25) * Math.min(1, (dur + .7 - s) / .7), "#ffcf70");
  emitFor(dur, 300, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TURN, r = rnd(.26, .42);
      if (i % 4 === 0) emit("glow", x + Math.cos(a) * r, .04, z + Math.sin(a) * r, 0, rnd(1.2, 2.4), 0, rnd(.5, 1), .06, .02, ...GLINT, 1, 0, .5, 0, 3.2, x, z);
      else emit("glow", x + Math.cos(a) * r, .04, z + Math.sin(a) * r, 0, rnd(.9, 2), 0, rnd(.5, .9), .42, .12, ...VALOUR, .16, 0, .5, 0, 3.2, x, z);
    }
  });
  wake(dur * 1000 + 1200);
  return 1100;
}

// ---------- Swift Wind ----------
// Streaks of wind racing round the hero: bands with one bright head and a long tail, level where Tempest is a funnel.
const streakTex = canvasTex(256, 32, (g, w, h) => {
  const along = g.createLinearGradient(0, 0, w, 0);
  along.addColorStop(0, "rgba(255,255,255,0)"); along.addColorStop(.8, "rgba(255,255,255,.75)");
  along.addColorStop(.96, "rgba(255,255,255,1)"); along.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = along; g.fillRect(0, 0, w, h);
  g.globalCompositeOperation = "destination-in";
  const across = g.createLinearGradient(0, 0, 0, h);
  across.addColorStop(0, "rgba(0,0,0,0)"); across.addColorStop(.5, "rgba(0,0,0,1)"); across.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = across; g.fillRect(0, 0, w, h);
});
const streakGeo = new THREE.CylinderGeometry(1, 1, 1, 40, 1, true, 0, Math.PI * 1.25);
// Each streak: radius, height over the floor, how thick, its speed, its tilt, where it starts.
const STREAKS = [[.42, .1, .07, 1.5, .05, 0], [.38, .24, .05, 1.9, -.09, 2.1], [.44, .36, .045, 1.25, .1, 4], [.36, .52, .04, 2.1, -.06, 5.2]];
function gusts(strength) {
  const g = new THREE.Group();
  const bands = STREAKS.map(([r, y, thick, speed, tilt, a0]) => {
    const mat = new THREE.MeshBasicMaterial({ map: streakTex, color: "#dcecf2", transparent: true, opacity: strength, depthWrite: false, side: THREE.DoubleSide });
    const m = new THREE.Mesh(streakGeo, mat), lean = new THREE.Group();
    m.scale.set(r, thick, r);
    m.userData.shared = true;
    m.renderOrder = 2;
    lean.position.y = y; lean.rotation.x = tilt;
    lean.add(m); g.add(lean);
    return { m, mat, speed, a0 };
  });
  return { g, spin: a => { for (const b of bands) b.m.rotation.y = b.a0 + a * b.speed; }, fade: k => { for (const b of bands) b.mat.opacity = strength * k; } };
}
const BREEZE = [.42, .48, .52];
function swiftWind(x, z) {
  const dur = 1.7, w = gusts(.95);
  w.g.position.set(x, 0, z);
  effect(w.g, dur * 1000, k => {
    const s = k * dur, grown = smoothly(s / .5);
    w.g.scale.set(1.5 - .4 * grown, .3 + 1.5 * grown, 1.5 - .4 * grown);      // closes on the hero as it climbs
    w.spin(s * 9);
    w.fade(Math.min(1, s / .25) * Math.min(1, (dur - s) / .5));
  });
  emitFor(dur - .4, 60, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TURN, r = rnd(.35, .6);
      emit("smoke", x + Math.cos(a) * r, rnd(.03, .9), z + Math.sin(a) * r, 0, rnd(.1, .5), 0, rnd(.4, .8), .1, .22, ...BREEZE, .3, 0, 0, 0, 9, x, z);
    }
  });
  wake(dur * 1000 + 700);
  return 1200;
}
const smoothly = k => { const t = Math.min(1, Math.max(0, k)); return t * t * (3 - 2 * t); };

// ---------- Veil of Mist ----------
const HAZE = [.4, .46, .54];
function veil(x, z) {
  const dur = 1.6;
  emitFor(dur, 85, (n, t) => {                // mist runs in along the floor, then climbs round the hero
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TURN, r = rnd(.5, .8) - .4 * t, life = rnd(1.1, 1.8);
      emit("smoke", x + Math.cos(a) * r, rnd(.05, .2 + .8 * t), z + Math.sin(a) * r, -Math.cos(a) * .25, rnd(.05, .35), -Math.sin(a) * .25, life,
           .4, .95, ...HAZE.map(v => v * rnd(.6, 1.15)), .2, 0, .4, 0, rnd(.8, 1.6), x, z);
    }
  });
  wake(dur * 1000 + 1800);
  return 1500;
}

// ---------- Pass Through Rock ----------
const GRIT = [.34, .3, .25];
function rockWalk(x, z) {
  const dur = 1.4;
  emitFor(dur, 130, n => {                    // dust streams up off the hero, with sparkling grains in it
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TURN, r = rnd(.14, .34), y = rnd(.05, .95);
      emit("smoke", x + Math.cos(a) * r, y, z + Math.sin(a) * r, Math.cos(a) * .15, rnd(.1, .5), Math.sin(a) * .15, rnd(.5, 1), .09, .26, ...GRIT.map(v => v * rnd(.6, 1.3)), .5, 0, .5, 0, 1.4, x, z);
      if (i % 2 === 0) emit("glow", x + Math.cos(a) * r, y, z + Math.sin(a) * r, 0, rnd(.1, .5), 0, rnd(.4, .9), .03, .012, 1.1, .95, .7, .9, 0, .3, 0, 1.4, x, z);
    }
  });
  wake(dur * 1000 + 900);
  return 1200;
}
// A hero has just stepped through the wall between two squares: dust bursts out of it on both sides.
function wallDust([ax, ay], [bx, by]) {
  const x = (ax + bx) / 2 + .5, z = (ay + by) / 2 + .5, nx = bx - ax, nz = by - ay;      // n: the way through
  for (let i = 0; i < 70; i++) {
    const side = i % 2 ? 1 : -1, off = rnd(-.38, .38), v = rnd(.3, 1.2) * side;
    emit("smoke", x + nz * off + nx * .08 * side, rnd(.05, 1), z + nx * off + nz * .08 * side, nx * v, rnd(-.1, .35), nz * v, rnd(.6, 1.3),
         .16, .5, ...GRIT.map(c => c * rnd(.5, 1.3)), .6, .25, 1.8);
  }
  wake(1600);
}

// ---------- Casting ----------
const CASTS = { tempest, sleep, rockSkin, courage, swiftWind, veil, rockWalk };
// r: {fx, at: [x, y] the target's square, dread: a monster cast it}. Returns the ms until its outcome may show, or 0
// when the spell is not one of these (then it is particles.js spell's).
function castSpell(r) {
  const play = CASTS[r && r.fx];
  return play && r.at ? play(r.at[0] + .5, r.at[1] + .5, !!r.dread) : 0;
}

// ---------- The looks that stay ----------
// What a figure's surfaces look like under a spell: each is the painted colour (colour times texture) changed. stone is
// Quest 7's statue, all grey; Rock Skin keeps some of the paint and is cracked, so the two are told apart.
const grey = dot(materialColor.rgb, vec3(.299, .587, .114));
const crack = smoothstep(0, .09, abs(mx_noise_float(positionGeometry.mul(9))));
const SURFACE = {
  stone: vec4(vec3(grey).mul(vec3(.95, .94, .9)), materialColor.a),
  rockSkin: vec4(mix(materialColor.rgb, vec3(grey.mul(1.1).add(.24)).mul(vec3(1, .96, .88)), .88).mul(mix(.25, 1, crack)), materialColor.a),
  // See-through (GLASS below): a pale ghost under the Veil, and stone-coloured with holes worn in it for Pass Through Rock.
  veil: vec4(mix(materialColor.rgb, vec3(grey), .45).mul(vec3(.95, 1.1, 1.3)).add(vec3(.07, .09, .12)), .62),
  rockWalk: vec4(mix(materialColor.rgb, vec3(grey.mul(.9).add(.3)).mul(vec3(1.08, .96, .78)), .82).mul(mix(.75, 1.15, smoothstep(-.2, .2, mx_noise_float(positionGeometry.mul(14))))),
    mix(.45, 1, smoothstep(-.15, .2, mx_noise_float(positionGeometry.mul(6))))),
  sleep: vec4(mix(materialColor.rgb, vec3(grey), .55).mul(vec3(.5, .62, 1.05)), materialColor.a),
  cloud: vec4(mix(materialColor.rgb, vec3(grey), .55).mul(vec3(.56, .4, .76)), materialColor.a),     // paralyzed: Cloud of Dread
  // Drained, "white with fear" (Dave, 17 Dec 2026): ashen and cold, a little sickly; dread.js puts a shadow under them.
  fear: vec4(mix(materialColor.rgb, vec3(grey.mul(.5).add(.55)), .85).mul(vec3(.88, 1, .78)), materialColor.a),
};
const GLASS = new Set(["veil", "rockWalk"]);
// Each surface is a copy of the model's material in its node version (the renderer's own conversion, so any material
// type works). Kept, one per material and look: figures are rebuilt with every step, and a new material each time means
// building its shader again.
const surfaces = new Map();
function coat(g, look) {
  g.traverse(o => {
    if (!o.isMesh || !o.material || o.name === "facing") return;
    const key = o.material.uuid + look;
    let m = surfaces.get(key);
    if (!m) {
      m = renderer.library.fromMaterial(o.material.clone());
      if (!m) return;                         // a material with no node version: left as it is
      m.colorNode = SURFACE[look];
      if (GLASS.has(look)) m.transparent = true;
      if (o.userData.shared) surfaces.set(key, m);      // a picture standee's material is made anew each time: not kept
    }
    o.material = m;
  });
}

// The looks in this build and the last: figure key -> {kind: when it began (ms)}; `old` is null before the first.
let looks = new Map(), old = null, quest = null;
let winds = [];                               // the whirlwinds standing now: {w, since}
let props = [];                               // and the vines, threads and rings (dread.js prop)
// Which looks a figure has, from the state alone.
function kindsOf(fig) {
  const has = k => (fig.effects || []).some(e => e.kind === k), out = [];
  // In this order: the first with a SURFACE is the figure's coat.
  for (const [kind, look] of [["stone", "stone"], ["sleep", "sleep"], ["paralyzed", "cloud"], ["veilOfMist", "veil"], ["passThroughRock", "rockWalk"],
    ["rockSkin", "rockSkin"], ["fear", "fear"], ["restrained", "grasp"], ["commanded", "command"], ["dreadlights", "dreadlights"]])
    if (has(kind)) out.push(look);
  if ((fig.effects || []).some(e => (e.kind === "moveMult" || e.kind === "moveDice") && e.src === "Swift Wind")) out.push("swiftWind");
  // Staggered/Tempest monster or hero (v1.4 actionsPenalty or legacy missTurn/skipRound).
  if (has("missTurn") || has("actionsPenalty") || (fig.actionsPenalty || 0) > 0 || (fig.skipRound != null && fig.skipRound === S.round)) out.push("tempest");
  if (has("courage") || (fig.effects || []).some(e => e.kind === "attackDice" && e.breakNoLos)) out.push("courage");
  return out;
}
// board3d.js build calls startLooks, then dress for each figure (through figures.js), then endLooks.
function startLooks() { old = quest === (S && S.quest) ? looks : null; quest = S && S.quest; looks = new Map(); winds = []; props = []; }
// Put on figure g (just built; nothing but its model in it yet) what its spells look like. key: as anim.js track.
function dress(g, key, fig) {
  const kinds = kindsOf(fig);
  if (!kinds.length) return;
  const was = (old && old.get(key)) || {}, now = {};
  for (const k of kinds) now[k] = was[k] ?? performance.now();
  looks.set(key, now);
  const surface = kinds.find(k => SURFACE[k]);      // one coat, the first in kindsOf's order
  if (surface) coat(g, surface);
  if (now.tempest !== undefined) {
    const w = whirlwind(key[0] === "h", .42);
    w.g.scale.set(1.05, .95, 1.05);
    g.add(w.g);
    winds.push({ w, since: now.tempest });
  }
  if (now.swiftWind !== undefined) {
    const w = gusts(.55);
    g.add(w.g);
    winds.push({ w, since: now.swiftWind });
  }
  const model = g.getObjectByName("model");
  for (const k of kinds) {
    const p = prop(k, model ? model.rotation.y : 0);
    if (p) { g.add(p.g); props.push(p); }
  }
}
// Where each hero stood at the last build, and who trails Swift Wind: figure key -> where the trail has got to.
let squares = new Map();
const trails = new Map();
// Was there a wall, a closed door or solid rock in this one step?
function throughWall(a, b) {
  if (!a || !b || Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) !== 1) return false;
  const d = a[0] !== b[0] ? "V" : "H", x = Math.max(a[0], b[0]), y = Math.max(a[1], b[1]);
  const rock = new Set((S.board && S.board.rock) || []);
  return (isWallEdge(d, x, y) && (S.doors || {})[`${d}:${x}:${y}`] !== "open") || rock.has(a.join()) || rock.has(b.join());
}
// The wind behind a hero walking on a Swift Wind roll: a little for every bit of floor covered.
function stepTrails() {
  for (const [key, was] of trails) {
    const g = figGroups.get(key);
    if (!g) continue;
    const dx = g.position.x - was.x, dz = g.position.z - was.z, far = Math.hypot(dx, dz);
    if (far < .04) continue;
    if (far < 2) for (let i = 0; i < Math.ceil(far * 26); i++) {
      const t = Math.random(), x = was.x + dx * t + rnd(-.22, .22), z = was.z + dz * t + rnd(-.22, .22);
      emit("smoke", x, rnd(.05, .8), z, dx / far * .5, rnd(-.02, .1), dz / far * .5, rnd(.45, .9), .1, .34, ...BREEZE, .28, 0, 1.2);
      if (i % 3 === 0) emit("glow", x, rnd(.1, .8), z, dx / far * .9, 0, dz / far * .9, rnd(.3, .6), .035, .015, .9, 1.15, 1.3, .8, 0, 1);
    }
    trails.set(key, g.position.clone());
  }
}
function endLooks() {
  const were = squares;
  squares = new Map(Object.entries((S && S.heroes) || {}).map(([id, h]) => ["h:" + id, [h.x, h.y]]));
  for (const key of trails.keys()) if (!S || "h:" + S.active !== key) trails.delete(key);
  if (!old) return;
  for (const [key, was] of old) {
    const g = figGroups.get(key);
    if (was.rockSkin !== undefined && g && !(looks.get(key) || {}).rockSkin) crackOff(g.position.x, g.position.z);
    // Swift Wind is used up by the roll; the hero trails it for as long as they walk on that roll.
    if (was.swiftWind !== undefined && g && !(looks.get(key) || {}).swiftWind && S.turn && (S.turn.moveRoll || S.turn.moveLeft > 0) && "h:" + S.active === key)
      trails.set(key, g.position.clone());
    // The last step of the move ends Pass Through Rock, so it is the look before the step that counts.
    if (was.rockWalk !== undefined && throughWall(were.get(key), squares.get(key))) wallDust(were.get(key), squares.get(key));
  }
}

// Each frame (board3d.js drawFrame): turn the whirlwinds, and give off what drifts round the others. True while
// something must keep moving.
const drifting = () => opt.gfx !== "light" && !reducedMotion();
const RATE = { sleep: 7, courage: 11, tempest: 16, veil: 8, rockWalk: 14, swiftWind: 5, cloud: 9, fear: 6, dreadlights: 16 };   // a second, each figure
let last = 0;
const debts = new Map();                      // figure key + look -> the part of a particle still owed
function stepLooks(now) {
  const dt = last ? Math.min(.1, (now - last) / 1000) : 0;
  last = now;
  const still = reducedMotion();
  for (const { w, since } of winds) { w.spin(still ? 0 : now / 1000 * 3.2); w.fade(still ? 1 : Math.min(1, Math.max(0, (now - since) / 700))); }
  if (trails.size && drifting()) stepTrails();
  for (const p of props) p.step(now / 1000, !drifting());       // threads sway and the ring flickers, with full graphics
  if (!looks.size) { debts.clear(); return false; }
  if (!drifting()) return false;
  let busy = props.length > 0;
  for (const [key, kinds] of looks) {
    const g = figGroups.get(key);
    if (!g) continue;
    for (const k of Object.keys(kinds)) {
      if (!RATE[k]) continue;
      busy = true;
      const id = key + k, owed = (debts.get(id) || 0) + RATE[k] * dt, n = Math.floor(owed);
      debts.set(id, owed - n);
      for (let i = 0; i < n; i++) DRIFT[k](g, key[0] === "h");
    }
  }
  return busy;
}
const DRIFT = {
  // Slow mist off the sleeper.
  sleep(g, dread) {
    const a = Math.random() * TURN, d = rnd(.05, .3), [r, gr, b] = MIST[side(dread)];
    emit("smoke", g.position.x + Math.cos(a) * d, rnd(.15, .9), g.position.z + Math.sin(a) * d, 0, rnd(.08, .2), 0, rnd(2.2, 3.4), .4, .95, r, gr, b, .13, 0, 0, 0, .35, g.position.x, g.position.z);
  },
  // Glints of gold circling the weapon arm (not rising off it, as embers do): a model faces +z as made, so its right hand is towards -x, turned with it.
  courage(g) {
    const model = g.getObjectByName("model"), a = model ? model.rotation.y : 0, out = -.24, ahead = .1;
    const x = g.position.x + out * Math.cos(a) + ahead * Math.sin(a), z = g.position.z - out * Math.sin(a) + ahead * Math.cos(a);
    const b = Math.random() * TURN, r = rnd(.12, .2);
    emit("glow", x + Math.cos(b) * r, rnd(.35, .85), z + Math.sin(b) * r, 0, rnd(-.03, .06), 0, rnd(1.3, 2.2), .05, .02, ...GLINT, 1, 0, 0, 0, 2.2, x, z);
  },
  veil(g) {
    const a = Math.random() * TURN, d = rnd(.1, .4), { x, z } = g.position;
    emit("smoke", x + Math.cos(a) * d, rnd(.05, .8), z + Math.sin(a) * d, 0, rnd(.02, .1), 0, rnd(2, 3.2), .4, .85, ...HAZE, .13, 0, 0, 0, .5, x, z);
  },
  rockWalk(g) {                                // grains running off the hero to the floor
    const a = Math.random() * TURN, d = rnd(.12, .26), { x, z } = g.position;
    emit("smoke", x + Math.cos(a) * d, rnd(.3, .95), z + Math.sin(a) * d, 0, -.1, 0, rnd(.6, 1.1), .06, .12, ...GRIT, .6, .5);
  },
  swiftWind(g) {
    const a = Math.random() * TURN, { x, z } = g.position;
    emit("smoke", x + Math.cos(a) * .42, rnd(.04, .5), z + Math.sin(a) * .42, 0, .05, 0, rnd(.5, .9), .08, .2, ...BREEZE, .25, 0, 0, 0, 5, x, z);
  },
  tempest(g, dread) { windDust(g.position.x, g.position.z, dread, 3.4); },
  ...DREAD_DRIFT,
};
// For b3d.stats(): the looks on the board now, as "m:wm1 sleep".
const lookList = () => [...looks].flatMap(([key, kinds]) => Object.keys(kinds).map(k => `${key} ${k}`));

export { castSpell, dress, endLooks, lookList, startLooks, stepLooks };
