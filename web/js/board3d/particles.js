// board3d/particles.js: sparks, embers, smoke and spell fire in the 3D view (issue #135 step 4). Only what the game
// state and its fx events already say happened is shown; nothing here decides anything, and the random spread of
// a spark is the browser's own (game dice stay on the server).
//
// How it draws: each kind of particle is ONE instanced sprite (a camera-facing quad per particle, three's way of
// drawing points of any size), so every effect on screen costs two draw calls in all: "glow" (added onto the
// picture: fire, sparks, embers, healing light; brighter than white, so the bloom in post.js catches it) and
// "smoke" (painted over it: dust and smoke). Particles live in fixed arrays; a dead one is swapped with the last
// live one, so a frame allocates nothing. The simulation runs on the CPU in step(), called by draw.
//
// What it owns: the pools, the effects (burst, puff, embers, spells) and the ambient emitters (embers from the
// torch flames, dust in the torchlight). What it does not own: when an effect plays (board3d.js fx, from
// js/board/fx.js and cards.js), the fire simulated on the graphics card (gpufire.js, WebGPU only) or where the torches are (dungeon.js flames, lights.js spots).

import * as THREE from "three";
import { instancedBufferAttribute, texture, vec4 } from "three/tsl";
import { opt, reducedMotion, scene, wake } from "./core.js";
import { flames } from "./dungeon.js";
import { BLAST_SECONDS, BURN, column, fireBall, gpuCount, headAt, stepFire, WRATH_SECONDS } from "./gpufire.js";
import { fireLight, spots } from "./lights.js";

// How many particles may live at once, per kind (issue #135's budget: about 5,000 in full graphics, 500 in light).
const BUDGET = { full: { glow: 4000, smoke: 1000 }, light: { glow: 400, smoke: 100 } };
const MAX = { glow: BUDGET.full.glow, smoke: BUDGET.full.smoke };   // the arrays are made once at the full size

// A soft round spot, the picture every particle is drawn with (white: the colour comes per particle).
function spotTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d"), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  gr.addColorStop(0, "rgba(255,255,255,1)");
  gr.addColorStop(.35, "rgba(255,255,255,.6)");
  gr.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = gr;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}
const SPOT = spotTexture();

// One pool: the simulation arrays and the instanced sprite that draws them.
// Per particle: position p, velocity v, age and life (seconds), size from s0 to s1, colour rgb (may be over 1 to
// glow) and alpha a0, fading to 0 at the end; gravity g (units per second squared, + is down), drag (per second);
// cool: how much of its green and blue it loses by the end (fire: orange when new, deep red as it dies); spin: how fast
// it is carried round the point c (radians per second, on top of its velocity; 0: it is not), for whirlwinds and mist.
function makePool(kind, blending) {
  const n = MAX[kind];
  const pos = new Float32Array(n * 3), col = new Float32Array(n * 4), size = new Float32Array(n);
  const P = { n, live: 0, kind,
    p: new Float32Array(n * 3), v: new Float32Array(n * 3), age: new Float32Array(n), life: new Float32Array(n),
    s0: new Float32Array(n), s1: new Float32Array(n), rgb: new Float32Array(n * 3), a0: new Float32Array(n),
    g: new Float32Array(n), drag: new Float32Array(n), cool: new Float32Array(n),
    spin: new Float32Array(n), c: new Float32Array(n * 2),
    attrPos: new THREE.InstancedBufferAttribute(pos, 3), attrCol: new THREE.InstancedBufferAttribute(col, 4),
    attrSize: new THREE.InstancedBufferAttribute(size, 1) };
  for (const a of [P.attrPos, P.attrCol, P.attrSize]) a.setUsage(THREE.DynamicDrawUsage);
  const mat = new THREE.PointsNodeMaterial({ transparent: true, depthWrite: false, blending, sizeAttenuation: true });
  const c = instancedBufferAttribute(P.attrCol), t = texture(SPOT);
  mat.positionNode = instancedBufferAttribute(P.attrPos);
  mat.sizeNode = instancedBufferAttribute(P.attrSize);
  mat.colorNode = vec4(c.xyz, c.w.mul(t.w));
  P.sprite = new THREE.Sprite(mat);
  P.sprite.count = 0;
  P.sprite.frustumCulled = false;            // its own bounds are one point; the particles are everywhere
  P.sprite.renderOrder = kind === "glow" ? 3 : 2;
  P.sprite.userData.shared = true;
  scene.add(P.sprite);
  return P;
}
const pools = {
  glow: makePool("glow", THREE.AdditiveBlending),
  smoke: makePool("smoke", THREE.NormalBlending),
};

// Add one particle; false when the kind is at its budget (the effect just has fewer).
function emit(kind, x, y, z, vx, vy, vz, life, s0, s1, r, g, b, a, grav = 0, drag = 0, cool = 0, spin = 0, cx = 0, cz = 0) {
  const P = pools[kind];
  if (P.live >= BUDGET[opt.gfx === "light" ? "light" : "full"][kind]) return false;
  const i = P.live++;
  P.p[i * 3] = x; P.p[i * 3 + 1] = y; P.p[i * 3 + 2] = z;
  P.v[i * 3] = vx; P.v[i * 3 + 1] = vy; P.v[i * 3 + 2] = vz;
  P.age[i] = 0; P.life[i] = life; P.s0[i] = s0; P.s1[i] = s1;
  P.rgb[i * 3] = r; P.rgb[i * 3 + 1] = g; P.rgb[i * 3 + 2] = b; P.a0[i] = a;
  P.g[i] = grav; P.drag[i] = drag; P.cool[i] = cool;
  P.spin[i] = spin; P.c[i * 2] = cx; P.c[i * 2 + 1] = cz;
  return true;
}
// Move particle j into slot i (when i died).
function moveDown(P, i, j) {
  for (const arr of [P.p, P.v, P.rgb]) { arr[i * 3] = arr[j * 3]; arr[i * 3 + 1] = arr[j * 3 + 1]; arr[i * 3 + 2] = arr[j * 3 + 2]; }
  for (const arr of [P.age, P.life, P.s0, P.s1, P.a0, P.g, P.drag, P.cool, P.spin]) arr[i] = arr[j];
  P.c[i * 2] = P.c[j * 2]; P.c[i * 2 + 1] = P.c[j * 2 + 1];
}
function stepPool(P, dt) {
  let i = 0;
  while (i < P.live) {
    P.age[i] += dt;
    if (P.age[i] >= P.life[i]) { P.live--; if (i < P.live) moveDown(P, i, P.live); continue; }
    const k = Math.max(0, 1 - P.drag[i] * dt);
    P.v[i * 3] *= k; P.v[i * 3 + 1] = (P.v[i * 3 + 1] - P.g[i] * dt) * k; P.v[i * 3 + 2] *= k;
    P.p[i * 3] += P.v[i * 3] * dt; P.p[i * 3 + 1] += P.v[i * 3 + 1] * dt; P.p[i * 3 + 2] += P.v[i * 3 + 2] * dt;
    if (P.spin[i]) {
      const s = Math.sin(P.spin[i] * dt), c = Math.cos(P.spin[i] * dt), dx = P.p[i * 3] - P.c[i * 2], dz = P.p[i * 3 + 2] - P.c[i * 2 + 1];
      P.p[i * 3] = P.c[i * 2] + dx * c - dz * s; P.p[i * 3 + 2] = P.c[i * 2 + 1] + dx * s + dz * c;
    }
    if (P.p[i * 3 + 1] < .02 && P.v[i * 3 + 1] < 0) { P.p[i * 3 + 1] = .02; P.v[i * 3 + 1] *= -.3; P.v[i * 3] *= .6; P.v[i * 3 + 2] *= .6; }
    i++;
  }
  const pos = P.attrPos.array, col = P.attrCol.array, size = P.attrSize.array;
  for (let j = 0; j < P.live; j++) {
    const t = P.age[j] / P.life[j];
    pos[j * 3] = P.p[j * 3]; pos[j * 3 + 1] = P.p[j * 3 + 1]; pos[j * 3 + 2] = P.p[j * 3 + 2];
    // Fade in over the first tenth, out over the last half.
    const fade = Math.min(1, t * 10) * (t < .5 ? 1 : (1 - t) * 2);
    const warm = 1 - P.cool[j] * t;
    col[j * 4] = P.rgb[j * 3]; col[j * 4 + 1] = P.rgb[j * 3 + 1] * warm; col[j * 4 + 2] = P.rgb[j * 3 + 2] * warm; col[j * 4 + 3] = P.a0[j] * fade;
    size[j] = P.s0[j] + (P.s1[j] - P.s0[j]) * t;
  }
  P.sprite.count = P.live;
  if (P.live || P.wasLive) P.attrPos.needsUpdate = P.attrCol.needsUpdate = P.attrSize.needsUpdate = true;
  P.wasLive = P.live > 0;
}

// ---------- Effects ----------
const rnd = (a, b) => a + Math.random() * (b - a);
// A random direction in a hemisphere above the floor, times speed between lo and hi.
function spray(lo, hi, up = .6) {
  const a = Math.random() * Math.PI * 2, e = Math.random() * up, s = rnd(lo, hi);
  return [Math.cos(a) * Math.cos(e) * s, Math.sin(e) * s + rnd(0, hi * .4), Math.sin(a) * Math.cos(e) * s];
}
const HIT_Y = .55;                           // about chest height on a figure
// Effects that keep emitting for a while (a fireball in flight, a column of fire): emitFor(seconds, rate, run) calls
// run(n, t) every frame with how many particles are due and how far through it is (0 to 1; exactly 1 once, the last
// time). rate is per second, never per frame: a 144 Hz screen used to get more than twice the fire of a 60 Hz one.
const emitters = [];
function emitFor(dur, rate, run) { emitters.push({ dur, rate, run, age: 0, debt: 0 }); }

// A weapon strikes home: hot sparks off the figure on square (x, y).
function sparks(x, y, n = 36, hot = true) {
  for (let i = 0; i < n; i++) {
    const [vx, vy, vz] = spray(1.2, 3.2, .9);
    if (hot) emit("glow", x + .5, HIT_Y, y + .5, vx, vy, vz, rnd(.3, .6), .05, .02, 3.2, 1.6, .5, 1, 7, .8);
    else emit("glow", x + .5, HIT_Y, y + .5, vx, vy, vz, rnd(.2, .4), .04, .015, 1.8, 1.9, 2.2, 1, 7, .8);
  }
  wake(800);
}
// A monster is slain: a puff of dust round its feet and a last few sparks.
function puff(x, y) {
  for (let i = 0; i < 26; i++) {
    const [vx, vy, vz] = spray(.3, .9, .5);
    emit("smoke", x + .5 + vx * .2, rnd(.05, .5), y + .5 + vz * .2, vx, vy * .4, vz, rnd(.8, 1.4), .18, .55, .42, .36, .3, .55, -.15, 1.6);
  }
  sparks(x, y, 18);
  wake(1500);
}
// The flash colours js/board/fx.js uses (fxFlash): red a hit, green a block, gold a kill (the puff follows).
function onFlash(x, y, color) {
  if (color === "#e0483f") sparks(x, y);
  else if (color === "#5fbf73") sparks(x, y, 12, false);
  else if (color === "#ffcf5a") sparks(x, y, 24);
}

// One lick of spell fire. The particles are added together where they overlap, so each is dim and nearly pure red:
// brighter or yellower ones pile up to white (Dave, 15 Dec 2026: spell fire should be red or orange red).
const FIRE = { rgb: [1.3, .15, .008], alpha: .45, cool: .8 };
function fire(x, y, z, vx, vy, vz, life, s0, s1, grav, drag) {
  emit("glow", x, y, z, vx, vy, vz, life, s0, s1, ...FIRE.rgb, FIRE.alpha, grav, drag, FIRE.cool);
}

// The light the fire throws on the room (lights.js fireLight). blaze(seconds, run): run(s) places the lamp and
// returns its strength s seconds in (a room's torch is about 6). One lamp: the newest spell has it.
const BLAZE = { ball: 7, blast: 26, burn: 10, wrath: 18 };
const LAMP_Y = 2;                            // over the target's head: lower, the lamp is inside the figure and burns it white
// color: the lamp's, fire's own unless the spell has another (Courage is gold).
let lit = null;
const FIRELIGHT = fireLight.color.clone();
function blaze(dur, run, color = FIRELIGHT) { lit = { dur, run, age: 0 }; fireLight.color.set(color); }
function stepBlaze(dt) {
  if (!lit) return false;
  const s = lit.age += dt;
  if (s >= lit.dur) { lit = null; fireLight.intensity = 0; return false; }
  fireLight.intensity = Math.max(0, lit.run(s)) * (.88 + .08 * Math.sin(s * 31) + .06 * Math.sin(s * 53 + 1));   // it flickers
  return true;
}
// Hot embers thrown up over (x, z), for the fires simulated on the graphics card.
function embers(n, x, z, wide) {
  for (let i = 0; i < n; i++)
    emit("glow", x + rnd(-.25, .25), rnd(.2, 1.2), z + rnd(-.25, .25), rnd(-wide, wide), rnd(1, 2.6), rnd(-wide, wide), rnd(.6, 1.4), .035, .012, 3, .8, .1, 1, .6, .5, .6);
}

// A spell's animation (the server's "spell" fx event, played by js/board/fx.js after the card closes). Each returns
// how long until the board may show what it did (the resist dice, the wound, the fall or the healing): when the fire
// or light has reached the target, and for Ball of Flame a moment later.
// Ball of Flame's flight: seconds per square, and the least and most it may take however near or far the target is
// (slow enough to watch: Dave, 16 Dec 2026).
const FLIGHT = { square: .35, least: 1.2, most: 3 };
const WATCH = 1;                             // seconds the fire has the screen to itself before the resist dice are thrown
function fireball(from, at) {
  const a = new THREE.Vector3(from[0] + .5, .7, from[1] + .5), b = new THREE.Vector3(at[0] + .5, .7, at[1] + .5);
  const dur = Math.min(FLIGHT.most, Math.max(FLIGHT.least, a.distanceTo(b) * FLIGHT.square)), head = new THREE.Vector3();
  blaze(dur + BURN + .5, s => {                // carried by the ball, a flash as it bursts, then a glow while the target burns
    if (s < dur) { headAt(a, b, s / dur, fireLight.position); return BLAZE.ball; }
    fireLight.position.set(b.x, LAMP_Y, b.z);
    const since = s - dur, flash = BLAZE.blast * Math.max(0, 1 - since / .9) ** 2;
    return Math.max(flash, BLAZE.burn * Math.min(1, (BURN + .5 - since) / .8));
  });
  if (fireBall(a, b, dur)) {                   // on the graphics card (gpufire.js); here only the embers of the blast
    emitFor(dur, 0, (n, t) => { if (t >= 1) embers(50, b.x, b.z, 1.6); });
    wake((dur + BLAST_SECONDS) * 1000);
    return (dur + WATCH) * 1000;
  }
  emitFor(dur, 360, (n, t) => {
    const { x, y, z } = headAt(a, b, t, head);
    for (let i = 0; i < n; i++) fire(x + rnd(-.06, .06), y + rnd(-.06, .06), z + rnd(-.06, .06), rnd(-.3, .3), rnd(0, .5), rnd(-.3, .3), rnd(.2, .45), .34, .1, -.5, 1);
    if (t >= 1) { explode(at[0], at[1]); burnOn(b.x, b.z); }
  });
  wake((dur + BURN) * 1000 + 1500);
  return (dur + WATCH) * 1000;
}
// The target burns on after the blast (the CPU's fire; on the graphics card it is one of gpufire.js's clouds).
function burnOn(x, z) {
  emitFor(BURN, 260, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2, r = rnd(0, .28);
      fire(x + Math.cos(a) * r, rnd(.05, .7), z + Math.sin(a) * r, rnd(-.15, .15), rnd(.6, 1.4), rnd(-.15, .15), rnd(.3, .6), .26, .06, -.5, .8);
    }
  });
}
function explode(x, y) {
  for (let i = 0; i < 90; i++) {
    const [vx, vy, vz] = spray(.8, 2.6, 1.2);
    fire(x + .5, HIT_Y, y + .5, vx, vy, vz, rnd(.35, .8), .34, .1, 1.5, 2.2);
  }
  for (let i = 0; i < 20; i++) {
    const [vx, vy, vz] = spray(.2, .6, .8);
    emit("smoke", x + .5, rnd(.3, .8), y + .5, vx, vy + .3, vz, rnd(1, 1.6), .2, .6, .18, .15, .13, .5, -.1, 1);
  }
}
function fireWrath(at) {
  const [x, z] = [at[0] + .5, at[1] + .5], dur = 1;
  fireLight.position.set(x, LAMP_Y, z);
  blaze(dur + .8, s => BLAZE.wrath * Math.min(1, s / .3) * Math.min(1, (dur + .8 - s) / .6));   // up with the column, out with it
  if (column(new THREE.Vector3(x, 0, z))) {    // on the graphics card (gpufire.js); here only the embers it throws up
    emitFor(dur, 90, n => embers(n, x, z, .5));
    wake(WRATH_SECONDS * 1000);
    return 450;
  }
  emitFor(dur, 840, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2, r = rnd(0, .32);
      fire(x + Math.cos(a) * r, .05, z + Math.sin(a) * r, rnd(-.15, .15), rnd(1.4, 2.6), rnd(-.15, .15), rnd(.4, .7), .32, .08, -.4, .6);
    }
  });
  wake(dur * 1000 + 900);
  return 450;                                  // the column has risen around the target
}
function heal(at) {
  const [x, z] = [at[0] + .5, at[1] + .5], dur = 1.2;
  emitFor(dur, 240, n => {
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2, r = rnd(.15, .4);
      emit("glow", x + Math.cos(a) * r, rnd(.05, .4), z + Math.sin(a) * r, 0, rnd(.4, .8), 0, rnd(.8, 1.3), .06, .03, .9, 2.4, 1.2, 1, -.1, .2);
    }
  });
  wake(dur * 1000 + 1400);
  return 600;
}
function firebolt(from, at) {
  const a = new THREE.Vector3(from[0] + .5, .7, from[1] + .5), b = new THREE.Vector3(at[0] + .5, .7, at[1] + .5);
  const dur = Math.min(1.1, Math.max(.42, a.distanceTo(b) * .14)), head = new THREE.Vector3();
  blaze(dur + .55, s => {
    if (s < dur) { headAt(a, b, s / dur, fireLight.position); return BLAZE.ball * .55; }
    fireLight.position.set(b.x, LAMP_Y, b.z);
    const since = s - dur;
    return BLAZE.blast * .5 * Math.max(0, 1 - since / .55) ** 2;
  });
  emitFor(dur, 170, (n, t) => {
    const { x, y, z } = headAt(a, b, t, head);
    for (let i = 0; i < n; i++) {
      fire(x + rnd(-.03, .03), y + rnd(-.03, .03), z + rnd(-.03, .03),
           rnd(-.15, .15), rnd(0, .28), rnd(-.15, .15), rnd(.14, .28), .20, .05, -.4, 1.1);
    }
    if (t >= 1) {
      for (let i = 0; i < 36; i++) {
        const [vx, vy, vz] = spray(.55, 1.8, .9);
        fire(b.x, HIT_Y, b.z, vx, vy, vz, rnd(.24, .5), .22, .06, 1.4, 2.4);
      }
      embers(16, b.x, b.z, 1.0);
      for (let i = 0; i < 8; i++) {
        const [vx, vy, vz] = spray(.15, .45, .6);
        emit("smoke", b.x, rnd(.3, .7), b.z, vx, vy + .2, vz, rnd(.6, 1.0), .14, .38, .18, .15, .13, .38, -.1, 1);
      }
    }
  });
  wake((dur + .8) * 1000);
  return (dur + .35) * 1000;
}
function frostDart(from, at) {
  const a = new THREE.Vector3(from[0] + .5, .7, from[1] + .5), b = new THREE.Vector3(at[0] + .5, .7, at[1] + .5);
  const dur = Math.min(1.1, Math.max(.42, a.distanceTo(b) * .14)), head = new THREE.Vector3();
  emitFor(dur, 180, (n, t) => {
    const { x, y, z } = headAt(a, b, t, head);
    for (let i = 0; i < n; i++) {
      // Bright icy white-blue dart core + cool blue frost trail
      const hot = i % 3 === 0;
      emit("glow", x + rnd(-.03, .03), y + rnd(-.03, .03), z + rnd(-.03, .03),
           rnd(-.14, .14), rnd(-.06, .18), rnd(-.14, .14), rnd(.15, .32), hot ? .16 : .19, .04,
           hot ? 2.2 : .45, hot ? 2.8 : 1.5, hot ? 3.5 : 3.0, .95, -.2, 1.2);
    }
    if (t >= 1) {
      for (let i = 0; i < 40; i++) {
        const [vx, vy, vz] = spray(.6, 1.9, .95);
        const bright = i % 2 === 0;
        emit("glow", b.x, HIT_Y, b.z, vx, vy, vz, rnd(.28, .65), .18, .03,
             bright ? 2.1 : .4, bright ? 2.7 : 1.45, bright ? 3.5 : 3.0, 1, 1.2, 2.2);
      }
      for (let i = 0; i < 12; i++) {
        const [vx, vy, vz] = spray(.25, .7, .7);
        emit("smoke", b.x, rnd(.25, .75), b.z, vx, vy + .1, vz, rnd(.6, 1.1), .16, .46, .75, .90, 1.0, .35, -.05, 1.2);
      }
    }
  });
  wake((dur + .8) * 1000);
  return (dur + .35) * 1000;
}
function stoneFist(from, at) {
  const a = new THREE.Vector3(from[0] + .5, .65, from[1] + .5), b = new THREE.Vector3(at[0] + .5, .65, at[1] + .5);
  const dur = Math.min(1.0, Math.max(.45, a.distanceTo(b) * .25)), head = new THREE.Vector3();
  emitFor(dur, 140, (n, t) => {
    const { x, y, z } = headAt(a, b, t, head);
    for (let i = 0; i < n; i++) {
      emit("smoke", x + rnd(-.06, .06), y + rnd(-.06, .06), z + rnd(-.06, .06),
           rnd(-.2, .2), rnd(-.1, .25), rnd(-.2, .2), rnd(.2, .45), .18, .32, .45, .36, .24, .65, .6, 1.2);
    }
    if (t >= 1) {
      for (let i = 0; i < 34; i++) {
        const [vx, vy, vz] = spray(.7, 2.1, 1.1);
        emit("glow", b.x, HIT_Y, b.z, vx, vy, vz, rnd(.25, .55), .12, .03, 1.8, 1.3, .55, .95, 2.8, 1.8);
      }
      for (let i = 0; i < 16; i++) {
        const [vx, vy, vz] = spray(.35, 1.0, .9);
        emit("smoke", b.x, rnd(.2, .7), b.z, vx, vy + .15, vz, rnd(.6, 1.1), .2, .55, .42, .35, .26, .5, .3, 1.3);
      }
    }
  });
  wake((dur + .9) * 1000);
  return (dur + .45) * 1000;
}
function windBlast(from, at) {
  const a = new THREE.Vector3(from[0] + .5, .7, from[1] + .5), b = new THREE.Vector3(at[0] + .5, .7, at[1] + .5);
  const dur = Math.min(.95, Math.max(.38, a.distanceTo(b) * .13)), head = new THREE.Vector3();
  emitFor(dur, 170, (n, t) => {
    const { x, y, z } = headAt(a, b, t, head);
    for (let i = 0; i < n; i++) {
      emit("smoke", x + rnd(-.08, .08), y + rnd(-.08, .08), z + rnd(-.08, .08),
           rnd(-.25, .25), rnd(-.1, .2), rnd(-.25, .25), rnd(.18, .36), .2, .42, .75, .88, .94, .4, 0, 1.4);
      if (i % 3 === 0) emit("glow", x, y, z, rnd(-.2, .2), rnd(-.1, .2), rnd(-.2, .2), rnd(.14, .28), .1, .03, 1.4, 2.1, 2.4, .85, 0, 1.4);
    }
    if (t >= 1) {
      for (let i = 0; i < 28; i++) {
        const [vx, vy, vz] = spray(.9, 2.4, 1.0);
        emit("smoke", b.x, HIT_Y, b.z, vx, vy, vz, rnd(.4, .85), .18, .55, .78, .9, .95, .42, -.1, 1.8);
      }
    }
  });
  wake((dur + .75) * 1000);
  return (dur + .35) * 1000;
}
const SPELLS = { fireball, firebolt, frostDart, stoneFist, windBlast, fireWrath, heal };
const PROJECTILE = new Set(["fireball", "firebolt", "frostDart", "stoneFist", "windBlast"]);
// r: {fx, from: [x, y] the caster's square, at: [x, y] the target's}. Returns the ms until its outcome may show (0: nothing).
function spell(r) {
  const play = SPELLS[r && r.fx];
  if (!play || !r.at) return 0;
  return PROJECTILE.has(r.fx) ? play(r.from || r.at, r.at) : play(r.at);
}

// ---------- Ambient: embers from the torches, dust in the torchlight (full graphics, motion allowed) ----------
const ambientOn = () => opt.gfx !== "light" && opt.torches && !reducedMotion();
const EMBER_RATE = 2.5, DUST_RATE = 1.2;     // per torch flame / per room light, a second
const flamePos = new THREE.Vector3();
let emberDebt = 0, dustDebt = 0;
function ambient(dt) {
  if (!ambientOn()) return;
  const lit = flames.filter(f => f.parent && f.parent.visible);
  emberDebt += lit.length * EMBER_RATE * dt;
  while (emberDebt >= 1 && lit.length) {
    emberDebt--;
    lit[Math.floor(Math.random() * lit.length)].getWorldPosition(flamePos);
    emit("glow", flamePos.x + rnd(-.03, .03), flamePos.y + .05, flamePos.z + rnd(-.03, .03),
         rnd(-.08, .08), rnd(.25, .5), rnd(-.08, .08), rnd(1.2, 2.2), .025, .01, 2.8, 1.3, .4, 1, -.05, .3);
  }
  const rooms = spots.filter(s => s.base >= 5);   // the room lights (lights.js); corridors are narrow and bare
  dustDebt += rooms.length * DUST_RATE * dt;
  while (dustDebt >= 1 && rooms.length) {
    dustDebt--;
    const s = rooms[Math.floor(Math.random() * rooms.length)];
    emit("glow", s.x + rnd(-1.4, 1.4), rnd(.2, 1.3), s.z + rnd(-1.4, 1.4), rnd(-.04, .04), rnd(-.02, .03), rnd(-.04, .04),
         rnd(3, 5), .02, .02, .55, .45, .3, .6, 0, 0);
  }
}

// ---------- Each frame ----------
let last = 0;
// Advance everything by the time since the last frame (at most a tenth of a second, so a hidden tab does not
// jump). Returns true while anything moves, so draw keeps the frame loop awake.
function step(nowMs) {
  const now = nowMs / 1000, dt = last ? Math.min(.1, now - last) : 0;
  last = now;
  for (let i = emitters.length - 1; i >= 0; i--) {
    const e = emitters[i], t = Math.min(1, (e.age += dt) / e.dur);
    e.debt += e.rate * dt;
    const n = Math.floor(e.debt);
    e.debt -= n;
    if (t >= 1) emitters.splice(i, 1);
    e.run(n, t);
  }
  ambient(dt);
  stepPool(pools.glow, dt);
  stepPool(pools.smoke, dt);
  const burning = stepFire(dt), glowing = stepBlaze(dt);
  return burning || glowing || ambientOn() || emitters.length > 0 || pools.glow.live > 0 || pools.smoke.live > 0;
}
const liveCounts = () => ({ glow: pools.glow.live, smoke: pools.smoke.live, gpu: gpuCount(), light: +fireLight.intensity.toFixed(2) });

export { blaze, BUDGET, emit, emitFor, fire, LAMP_Y, liveCounts, onFlash, puff, rnd, sparks, spell, step };
