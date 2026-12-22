// board3d/core.js: what every module of the 3D view shares (split out of board3d.js, issue #77): the settings and
// the model lists from models.json, the options (opt), the heroes' facings, the current game/state and the page's
// context, the renderer, scene, camera and orbit controls, the lights that are always there, the dungeon and
// figure groups, the cutaway list, and wake() (the frame loop's "keep drawing for a while").
//
// The state other modules read but only this one may set (a module cannot assign another module's exported let)
// changes through the set* functions here: setState (board3d.js update), setRoster, setReport, setPace, setReady.
// Imports only three.js, so every other module can use it at load time.

import * as THREE from "three";
import { OrbitControls } from "three/addons/OrbitControls.js";
import { H, setLayout, W } from "../layout.js";
import { wantsWebGL } from "../renderer.js";
import { reducedMotion } from "../shared.js";

// ---------- Settings ----------
const WALL_FULL = 0.95, WALL_LOW = 0.3;   // wall heights (a square is 1)
const WALL_T = 0.16;                      // wall thickness
const FIG_H = 1.2;                        // a picture standee's height
const STAIRS_DEPTH = .18;                 // how far the stairway model goes below the floor
const PIT_DEPTH = .3;                     // the same for the pit model
const SCONCE_Y = .4;                      // the bottom of a wall torch, above the floor
// Turns the torch model, made side-on (plate at -x, arm along +x but about 25 degrees off square), so its arm
// and torch stand straight out from the wall: a quarter turn less those 25 degrees (15 measured from the model's
// vertices, then 10 more by eye: Dave, 2 Dec 2026).
const SCONCE_TURN = -Math.PI / 2 + 25 * Math.PI / 180;
const VIEWS = ["front", "right", "back", "left"];
const FIGURE_VIEWS = { barbarian: VIEWS }; // the pictures we have so far: web/figures/<id>-<view>.png
// The figure models, keyed by hero id, monster type (data/monsters.json), ally id or a named monster's name, each
// with its height in squares (base to the top of the model). Each model was made on its own, at its own scale, so neither
// its size in the file nor its base says how big it should be next to the others: the height is set by eye
// here (the Dwarf a head shorter than the rest).
const FIGURE_MODELS = {};                 // id -> {height}: models.json "figures" (filled by init)
// The furniture models (web/models/furniture/<type>.glb). Each was made facing +z with its length along x, but
// at its own proportions: a table scaled to fill its 3x2 squares would stand taller than the heroes. So each is
// fitted to its footprint and then held to `height` (squares): pressed down to it, or with `shrink`, scaled down
// evenly (small pieces, where a squashed look would show). `repeat` puts that many copies side by side (a row of
// bookcases, not one bookcase stretched three squares). `wall`: the back stands against the wall. `fill`: stretch
// to the whole footprint instead of keeping the model's width-to-depth ratio.
const FURNITURE_MODELS = {};              // type -> {height, repeat, wall, fill, shrink}: models.json "furniture"
const FURN_PAD = .1;                      // room left around a furniture model inside its squares
// The other board pieces made as models (web/models/board/<name>.glb), each made facing +z. Until one loads,
// or without it, the simple version drawn in dungeon.js is used. secret_door is a found secret door (game/state
// secretFound, which only ever lists found ones: a secret door is not in game/state at all before that).
const BOARD_PIECES = [];                  // models.json "board": door, door_frame, stairs, remains, torch, pit, ...
// Dressing for rooms with no furniture (web/models/decor/<id>.glb, models.json "decor"): a banner, chains or crossed
// weapons on a wall, a heap of skulls in a corner. Only for show: it never blocks a square, is not in game/state,
// and the same room always gets the same pieces (see dressRooms). Each is held to `height` (squares) at its own
// proportions; `wall` pieces hang with their flat back on the wall, the others stand tucked into a corner.
const DECOR_MODELS = {};                  // id -> {height, wall}: models.json "decor"
const BASE_SLICE = 0.03;
// The widest a figure's base may be (radius, squares): a model made with a broad base (the gargoyle's wings and
// rock) is scaled down until its base fits its own square, so it never stands over the next one and the rings
// round it (ringFor) stay outside it (Dave, 3 Dec 2026: Verag's base hid the selection ring).
const BASE_MAX_R = .46;                  // the bottom 3% of a model's height is taken as its base
const TORCH_GAP = 5;                      // corridor torches are at least this many squares apart

// The current game/state and the roster (heroes and monster types from /api/roster), set by board3d.js.
let S = null, HERO = {}, MON = {};
let ctx = { interactive: false, selected: null };   // from the page with every update (see board3d.js update)
let report = () => {};                    // where load errors go (init's onStatus)
let pace = ms => ms;                      // the page's pace (init: core.js T, which follows SLOW)
let ready = null;                         // init's promise: the roster and the models list are in
let lastBoardW = 26, lastBoardH = 19;
function syncBoardBounds(w, h) {
  if (w === lastBoardW && h === lastBoardH) return;
  lastBoardW = w;
  lastBoardH = h;
  const cx = w / 2, cz = h / 2, span = Math.hypot(w, h);
  sun.position.set(cx - 9, Math.max(18, span * 0.55), cz - 7.5);
  sun.target.position.set(cx, 0, cz);
  Object.assign(sun.shadow.camera, {
    left: -(cx + 4),
    right: cx + 4,
    top: cz + 4,
    bottom: -(cz + 4),
    near: 1,
    far: Math.max(50, span + 25),
  });
  sun.shadow.camera.updateProjectionMatrix();
  ground.position.set(cx, -0.12, cz);
  const gScale = Math.max(1, Math.max(w, h) / 80);
  ground.scale.set(gScale, gScale, 1);
  controls.maxDistance = Math.max(40, span * 1.4);
}
function setState(state, context = {}) {
  S = state;
  setLayout(state && state.board && state.board.layout);
  syncBoardBounds(W, H);
  ctx = {
    interactive: !!context.interactive,
    selected: context.selected || null,
    spellTarget: context.spellTarget || null,
    held: context.held || null,
  };
}
function setRoster(heroes, monsters) { HERO = heroes; MON = monsters; }
function setReport(f) { report = f; }
function setPace(f) { pace = f; }
function setReady(p) { ready = p; }
// The settings (the board's Settings screen, js/board/settings.js and view3d.js, through setOption and setGraphics):
// walls: cut (cutaway), full, low. torches: torchlight on or off. camSpeed: how fast dragging and the wheel turn
// and zoom the camera (1 normal). all: draw the whole map, fog or not (console only). fig: how the figures are
// drawn: model, views4 or views1 (console only, see above).
// gfx: "full" or "light" (setGraphics): light draws fewer pixels, smaller shadows, no shadows from the models and
// only the torches nearest the spot looked at, for slower graphics chips (Dave's laptop drew 10 a second in full).
// tex: "painted" or "drawn" floor and wall textures (see Painted textures in dungeon.js).
const opt = { all: false, walls: "cut", torches: true, fig: "model", gfx: "full", camSpeed: 1, tex: "painted", follow: true };
// Each hero's facing, in quarter turns from north: 0 north, 1 east, 2 south, 3 west. A hero not in it faces
// south (FACE_DEFAULT), towards the players, until turned: any hero of any set (issue #66).
const FACE_DEFAULT = 2;
const facing = {};

// ---------- Renderer, scene, camera ----------
const canvas = document.createElement("canvas");   // the page puts it where it wants it (mount)
canvas.className = "view3d";
// WebGPURenderer (issue #135), on WebGPU or on its WebGL 2 backend: renderer.js says which (the Renderer setting).
// The picture is meant to be the same; `backend` is what it really got. It sets up its
// backend asynchronously, so this module waits for it at load: nothing that imports core.js runs before the
// renderer can draw and answer questions such as the anisotropy (a failure rejects board3d.js's import, which
// view3d.js reports as "3D could not start").
const renderer = new THREE.WebGPURenderer({ canvas, antialias: true, forceWebGL: await wantsWebGL() });
await renderer.init();
const backend = renderer.backend.isWebGPUBackend ? "webgpu" : "webgl";
// The sharpest texture filtering this graphics chip offers, for every texture the view makes or loads.
const MAX_ANISOTROPY = renderer.getMaxAnisotropy();
renderer.setPixelRatio(pixelRatio());
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
const scene = new THREE.Scene();
scene.background = new THREE.Color("#0e0b0a");
const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 200);
camera.position.set(13, 16, 30);
const controls = new OrbitControls(camera, canvas);
controls.target.set(13, 0, 9.5);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.screenSpacePanning = false;      // pan along the floor
controls.minDistance = 2.5;
controls.maxDistance = 40;
controls.minPolarAngle = 0.25;            // never straight down: standees look thin from above
controls.maxPolarAngle = 1.32;            // never below the floor
controls.update();

// Lights: a dim cool fill, a warm key light that casts the shadows, and torches in the explored rooms and corridors.
const fill = new THREE.HemisphereLight("#8a9bb8", "#3a2a1e", 0.9);
scene.add(fill);
const sun = new THREE.DirectionalLight("#ffe2b8", 1.6);
sun.position.set(4, 18, 2);
sun.target.position.set(13, 0, 9.5);
sun.castShadow = true;
sun.shadow.mapSize.set(4096, 4096);
Object.assign(sun.shadow.camera, { left: -17, right: 17, top: 14, bottom: -14, near: 1, far: 50 });
sun.shadow.bias = -0.0005;
sun.shadow.normalBias = 0.02;
scene.add(sun, sun.target);

// Below everything, a dark ground so the unexplored dungeon is a void, not the page background.
const ground = new THREE.Mesh(new THREE.PlaneGeometry(200, 200), new THREE.MeshStandardMaterial({ color: "#0b0908", roughness: 1 }));
ground.rotation.x = -Math.PI / 2;
ground.position.set(13, -0.12, 9.5);
scene.add(ground);

const dungeon = new THREE.Group();        // rebuilt on every state change
const figures = new THREE.Group();
scene.add(dungeon, figures);
// Cutaway walls: every wall piece, rock mass and door, so the ones between the camera and the spot it looks at
// can drop to low walls (updateCutaway, every frame). {im, i, x, z, sx, sz, full, low, h} for instanced pieces,
// {group, x, z, full, low, h} for doors.
const cutaway = [];

// Light graphics draw fewer pixels (see opt.gfx).
function pixelRatio() { return opt.gfx === "light" ? 1 : Math.min(window.devicePixelRatio, 2); }

// Size the drawing buffer to the canvas's box on the page (and the screen's pixel ratio, at most 2).
function resize() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  renderer.setPixelRatio(pixelRatio());
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  wake();
}
new ResizeObserver(resize).observe(canvas);

// The frame loop (board3d.js) draws every frame until activeUntil; wake() pushes that out by ms.
let activeUntil = 0;
function wake(ms = 400) { activeUntil = Math.max(activeUntil, performance.now() + ms); }

export { activeUntil, backend, BASE_MAX_R, BASE_SLICE, BOARD_PIECES, camera, canvas, controls, ctx, cutaway, DECOR_MODELS, dungeon, FACE_DEFAULT, facing, FIG_H, FIGURE_MODELS, FIGURE_VIEWS, figures, fill, FURN_PAD, FURNITURE_MODELS, HERO, MAX_ANISOTROPY, MON, opt, pace, PIT_DEPTH, ready, reducedMotion, renderer, report, resize, S, scene, SCONCE_TURN, SCONCE_Y, setPace, setReady, setReport, setRoster, setState, STAIRS_DEPTH, sun, TORCH_GAP, wake, WALL_FULL, WALL_LOW, WALL_T };
