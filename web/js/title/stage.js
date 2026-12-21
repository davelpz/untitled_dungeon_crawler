// title/stage.js: the moving 3D backdrop behind the title screen's two 3D looks (title/backdrop.js). Its own small three.js scene, apart from the game's 3D board
// (js/board3d), so the title can play before any game is loaded and costs nothing once it closes.
//
// Two scenes, from the same figure models the board uses (web/models, sized from models.json):
//   "hall": the four heroes in a torchlit hall, Zargon looming huge and dim behind them, embers rising.
//   "gaze": Zargon alone, close up, red light from below, fog drifting across and the odd flash of lightning.
//
// What it owns: the canvas, its renderer, scene and frame loop, made on start() and freed on stop().
// What it does not own: the menu (js/board/title.js) or which look is shown (title/backdrop.js).
// prefers-reduced-motion: one still frame, no drift, no flicker, no flashes.

import * as THREE from "three";
import { instancedBufferAttribute } from "three/tsl";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

// The heroes in the hall: the open campaign's party, from the server (/api/roster "party", issue #122). The base
// game's four while it is not known yet (the server not reached).
const BASE_PARTY = ["barbarian", "dwarf", "elf", "wizard"];
async function party() {
  try {
    const r = await (await fetch("/api/roster", { cache: "no-cache" })).json();
    return Array.isArray(r.party) && r.party.length ? r.party.slice(0, 4) : BASE_PARTY;
  } catch (e) { return BASE_PARTY; }
}
const reduced = () => window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

let renderer = null, scene = null, camera = null, raf = 0, t0 = 0, running = null;
let tick = () => {};                     // the scene's per-frame animation
const loader = new GLTFLoader();
const cache = {};                        // model id -> Promise of its loaded scene (kept between starts)
let heights = null;

// A model, scaled to `height` board units with its feet on y 0 and centred on x/z (like board3d/models.js, simpler:
// the title has no squares to fit a base to).
// relative: `height` is for a 1.0 figure and the figure keeps its own size from models.json, as on the board (Dave,
// 11 Dec 2026: the dwarf stood as tall as the others). Zargon is posed at a set size, so he passes false.
async function figure(id, height, relative = false) {
  if (!heights) heights = fetch("models/models.json").then(r => r.json()).then(j => j.figures || {}).catch(() => ({}));
  const own = relative ? ((await heights)[id] || {}).height || 1 : 1;
  return model(`models/${id}.glb`, height * own, id);
}
// Any model file, scaled the same way. `id` (a figure) must be listed in models.json; decor needs no listing.
async function model(url, height, id = null) {
  if (!heights) heights = fetch("models/models.json").then(r => r.json()).then(j => j.figures || {}).catch(() => ({}));
  const known = await heights;
  if (id && !known[id]) return null;
  cache[url] = cache[url] || new Promise(res => loader.load(url, g => res(g.scene), undefined, () => res(null)));
  const src = await cache[url];
  if (!src) return null;
  const root = src.clone(true);
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root, true);
  const k = height / (box.max.y - box.min.y);
  root.scale.setScalar(k);
  root.position.set(-(box.min.x + box.max.x) / 2 * k, -box.min.y * k, -(box.min.z + box.max.z) / 2 * k);
  root.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  const g = new THREE.Group();
  g.add(root);
  return g;
}

// A soft round dot drawn on a canvas: embers, torch flames and fog all use one.
function glowTexture(inner = "rgba(255,255,255,1)", outer = "rgba(255,255,255,0)", size = 64) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const x = c.getContext("2d"), gr = x.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  gr.addColorStop(0, inner); gr.addColorStop(1, outer);
  x.fillStyle = gr; x.fillRect(0, 0, size, size);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
// Patchy smoke: many faint blobs on one canvas, for the fog layers.
function smokeTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const x = c.getContext("2d");
  for (let i = 0; i < 40; i++) {
    const px = 40 + Math.random() * 176, py = 40 + Math.random() * 176, r = 20 + Math.random() * 60;
    const gr = x.createRadialGradient(px, py, 0, px, py, r);
    gr.addColorStop(0, "rgba(255,255,255,.18)"); gr.addColorStop(1, "rgba(255,255,255,0)");
    x.fillStyle = gr; x.fillRect(0, 0, 256, 256);
  }
  return new THREE.CanvasTexture(c);
}
function tiled(url, rx, ry) {
  const t = new THREE.TextureLoader().load(url);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(rx, ry);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

// Rising embers: points that drift up and sideways and start again at the bottom. WebGPURenderer draws THREE.Points
// one pixel wide, so they are one instanced sprite (a glowing quad per ember, its centre read from an instanced
// position attribute), the way three.js draws points of any size; size works as PointsMaterial's did (world units,
// smaller with distance).
function embers(n, area, color) {
  const pos = new Float32Array(n * 3), speed = new Float32Array(n);
  const reset = (i, anyY) => {
    pos[i * 3] = (Math.random() - .5) * area.w;
    pos[i * 3 + 1] = anyY ? Math.random() * area.h : 0;
    pos[i * 3 + 2] = area.z + (Math.random() - .5) * area.d;
    speed[i] = .15 + Math.random() * .35;
  };
  for (let i = 0; i < n; i++) reset(i, true);
  const at = new THREE.InstancedBufferAttribute(pos, 3);
  const mat = new THREE.PointsNodeMaterial({ size: .06, map: glowTexture(), color, transparent: true, opacity: .9,
                                             blending: THREE.AdditiveBlending, depthWrite: false });
  mat.positionNode = instancedBufferAttribute(at);
  const pts = new THREE.Sprite(mat);
  pts.count = n;
  pts.frustumCulled = false;              // the sprite's own bounds are one point, not the embers' spread
  pts.userData.step = (dt, t) => {
    for (let i = 0; i < n; i++) {
      pos[i * 3 + 1] += speed[i] * dt;
      pos[i * 3] += Math.sin(t * .8 + i) * .08 * dt;
      if (pos[i * 3 + 1] > area.h) reset(i, false);
    }
    at.needsUpdate = true;
  };
  return pts;
}

// A torch: a flickering warm light and a glowing flame you can see.
function torch(x, y, z, power) {
  const g = new THREE.Group();
  g.position.set(x, y, z);
  const light = new THREE.PointLight(0xff9a3c, power, 9, 1.6);
  g.add(light);
  const flame = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTexture("rgba(255,220,140,1)", "rgba(255,90,20,0)"),
                                                             blending: THREE.AdditiveBlending, depthWrite: false }));
  flame.scale.set(.7, .9, 1);
  g.add(flame);
  const seed = Math.random() * 100;
  g.userData.step = t => {
    const f = .78 + .14 * Math.sin(t * 9 + seed) + .08 * Math.sin(t * 23 + seed * 2);
    light.intensity = power * f;
    flame.scale.set(.6 + .12 * f, .8 + .2 * f, 1);
  };
  return g;
}

// ---------- the scenes ----------

// Each scene builds into the scene it was given: if the title closes while the models load, stop() drops the
// module's scene and the build carries on harmlessly into its own, which is never drawn.
async function buildHall(scene) {
  scene.background = new THREE.Color(0x07050a);
  scene.fog = new THREE.FogExp2(0x07050a, .09);
  camera.fov = 34;
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(16, 10),
                               new THREE.MeshStandardMaterial({ map: tiled("models/textures/room_floor.jpg", 8, 5), roughness: .95 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(16, 6),
                              new THREE.MeshStandardMaterial({ map: tiled("models/textures/wall.jpg", 8, 3), roughness: .9, color: 0x8a7a70 }));
  wall.position.set(0, 3, -4.2);
  scene.add(wall);
  scene.add(new THREE.HemisphereLight(0x6a5a7a, 0x120a08, .35));
  // A warm key light from the front and above, the only one casting shadows.
  const key = new THREE.SpotLight(0xffc890, 34, 14, Math.PI / 6, .6, 1.4);
  key.position.set(2.4, 5, 4.5);
  key.target.position.set(2, .5, 0);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  scene.add(key, key.target);
  const torches = [torch(-1.2, 2.1, -3.9, 9), torch(5.4, 2.1, -3.9, 9)];
  scene.add(...torches);
  // The room dressing the board uses: banners flanking Zargon on the back wall (wall pieces face +z), and a heap
  // of skulls and candles at each side of his feet, with a little candlelight of its own.
  const [banner, skulls] = await Promise.all([model("models/decor/banner.glb", 1.9), model("models/decor/skulls_candles.glb", .55)]);
  if (banner) {
    for (const x of [-.2, 4.4]) { const b = banner.clone(true); b.position.set(x, 1.1, -4.12); scene.add(b); }
  }
  if (skulls) {
    for (const [x, ry] of [[.8, .6], [3.4, -.6]]) {
      const s = skulls.clone(true); s.position.set(x, 0, -2.7); s.rotation.y = ry; scene.add(s);
      const glow = new THREE.PointLight(0xffb060, 2.5, 2.5, 1.5); glow.position.set(x, .6, -2.5); scene.add(glow);
      const seed = x * 7;
      torches.push({ userData: { step: t => { glow.intensity = 2.2 + .6 * Math.sin(t * 11 + seed) + .3 * Math.sin(t * 29 + seed); } } });
    }
  }
  // Zargon, three times the size, deep in the dark behind them, lit red from below.
  const z = await figure("zargon", 3.2);
  if (z) {
    z.position.set(2.1, 0, -3.5);
    scene.add(z);
    const red = new THREE.PointLight(0xff2a1a, 24, 7, 1.4);
    red.position.set(2.1, .3, -2.5);
    scene.add(red);
    torches.push({ userData: { step: t => { red.intensity = 22 + 6 * Math.sin(t * 1.3); } } });
  }
  // The heroes in a shallow arc round x 1.95, each turned a little toward the middle (four of them: x .6 to 3.3).
  const heroes = await party();
  const mid = (heroes.length - 1) / 2;
  const figs = await Promise.all(heroes.map(id => figure(id, 1, true)));
  figs.forEach((f, i) => {
    if (!f) return;
    f.position.set(1.95 + (i - mid) * .9, 0, .2 - Math.abs(i - mid) * .25);
    f.rotation.y = -(i - mid) * .5 * .35;
    scene.add(f);
  });
  const sparks = embers(220, { w: 9, h: 4, z: -1.2, d: 4 }, 0xffa040);
  sparks.position.x = 2;
  scene.add(sparks);
  const look = new THREE.Vector3(1.2, 1.25, -.8);
  tick = (t, dt) => {
    for (const o of torches) o.userData.step(t);
    sparks.userData.step(dt, t);
    camera.position.set(1.2 + Math.sin(t * .09) * .7, 1.3 + Math.sin(t * .13) * .12, 6 + Math.sin(t * .07) * .3);
    camera.lookAt(look);
  };
}

async function buildGaze(scene) {
  scene.background = new THREE.Color(0x040306);
  scene.fog = new THREE.FogExp2(0x040306, .12);
  camera.fov = 30;
  const amb = new THREE.HemisphereLight(0x405070, 0x100506, .12);
  scene.add(amb);
  const under = new THREE.PointLight(0xff3018, 22, 6, 1.3);
  under.position.set(0, .4, 1.2);
  scene.add(under);
  const rimL = new THREE.SpotLight(0xff4a2a, 30, 8, Math.PI / 6, .5);
  rimL.position.set(-2.5, 3, -2); rimL.target.position.set(0, 1.8, 0);
  const rimR = new THREE.SpotLight(0x8a3cff, 8, 8, Math.PI / 6, .5);
  rimR.position.set(2.5, 3, -2); rimR.target.position.set(0, 1.8, 0);
  scene.add(rimL, rimL.target, rimR, rimR.target);
  const z = await figure("zargon", 2.6);
  if (z) scene.add(z);
  // Fog: faint smoke planes drifting across in front of him and behind.
  const smoke = smokeTexture(), layers = [];
  for (let i = 0; i < 7; i++) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(7, 3.5), new THREE.MeshBasicMaterial({ map: smoke, transparent: true,
      opacity: .12, depthWrite: false, color: i % 2 ? 0x9a5a6a : 0x5a4a7a, blending: THREE.AdditiveBlending }));
    m.position.set((Math.random() - .5) * 4, .4 + Math.random() * 1.2, -1.5 + i * .55);
    m.userData.v = (.04 + Math.random() * .06) * (i % 2 ? 1 : -1);
    layers.push(m);
    scene.add(m);
  }
  const sparks = embers(120, { w: 4, h: 3.2, z: .6, d: 2 }, 0xff5a30);
  scene.add(sparks);
  // Lightning: now and then the cold light flares twice and the CSS overlay (.ts-flash) flashes with it.
  let nextBolt = 4 + Math.random() * 5, bolt = -1;
  const flashEl = document.querySelector("#title .ts-flash");
  tick = (t, dt) => {
    sparks.userData.step(dt, t);
    for (const m of layers) { m.position.x += m.userData.v * dt; if (Math.abs(m.position.x) > 3) m.userData.v *= -1; }
    under.intensity = 14 + 4 * Math.sin(t * 2.1) + 2 * Math.sin(t * 7.3);
    if (t > nextBolt) { bolt = t; nextBolt = t + 6 + Math.random() * 8; if (flashEl) { flashEl.classList.remove("on"); void flashEl.offsetWidth; flashEl.classList.add("on"); } }
    const since = t - bolt;
    amb.intensity = .12 + (since >= 0 && since < .5 ? (since < .08 || (since > .18 && since < .26) ? 3.5 : 0) : 0);
    camera.position.set(.75 + Math.sin(t * .11) * .2, 1.9 + Math.sin(t * .17) * .05, 3 - Math.sin(t * .08) * .15);
    camera.lookAt(.75, 1.75, 0);
  };
}

// ---------- start and stop ----------

function resize() {
  if (!renderer) return;
  const w = window.innerWidth, h = window.innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
function frame(now) {
  raf = requestAnimationFrame(frame);
  const t = (now - t0) / 1000;
  const dt = Math.min(.05, t - (frame.last || t));
  frame.last = t;
  tick(t, dt);
  renderer.render(scene, camera);
}

// Start scene `which` ("hall" or "gaze") on `canvas`. Starting the one already running does nothing. Resolves to
// false when this browser has no WebGL (title/backdrop.js then shows the plain look). The renderer is three.js's
// WebGPURenderer on its WebGL 2 backend, as on the board (issue #135), and starts asynchronously.
async function start(which, canvas) {
  if (running === which) return true;
  const fresh = stop();
  if (fresh && canvas && !canvas.isConnected) canvas = fresh;
  running = which;
  const made = new THREE.WebGPURenderer({ canvas, antialias: true, powerPreference: "high-performance", forceWebGL: true });
  renderer = made;
  try { await made.init(); } catch (e) {               // no WebGL 2
    if (renderer === made) { renderer = null; running = null; }
    return false;
  }
  if (renderer !== made) return true;                  // stopped (or another look started) while it set up
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;      // three.js dropped PCFSoftShadowMap and used this anyway
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(34, 1, .1, 60);
  tick = () => {};
  resize();
  window.addEventListener("resize", resize);
  const me = renderer;
  await (which === "gaze" ? buildGaze(scene) : buildHall(scene));
  if (renderer !== me) return true;               // stopped while the models loaded
  canvas.classList.add("on");
  t0 = performance.now();
  frame.last = 0;
  if (reduced()) { tick(3, 0); renderer.render(scene, camera); return true; }
  raf = requestAnimationFrame(frame);
  return true;
}
function stop() {
  cancelAnimationFrame(raf);
  raf = 0;
  window.removeEventListener("resize", resize);
  let fresh = null;
  if (renderer) {
    const oldCanvas = renderer.domElement;
    oldCanvas.classList.remove("on");
    try {
      const gl = renderer.backend && renderer.backend.gl;
      if (gl && gl.getExtension) {
        const ext = gl.getExtension("WEBGL_lose_context");
        if (ext) ext.loseContext();
      }
    } catch (e) { /* ignore if WebGPU or context already lost */ }
    renderer.dispose();
    if (oldCanvas.parentNode) {
      fresh = oldCanvas.cloneNode(false);
      oldCanvas.parentNode.replaceChild(fresh, oldCanvas);
    }
    renderer = null;
  }
  scene = null;
  running = null;
  return fresh;
}

export { start, stop };
