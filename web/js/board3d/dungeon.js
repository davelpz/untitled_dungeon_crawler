// board3d/dungeon.js: the dungeon layer, rebuilt only when what it shows changes (board3d.js dungeonKey): the
// floors (drawn or painted textures), the stairway, walls and posts, rock, doors, wall torches, rubble and known
// traps, and the cutaway that lowers the walls between the camera and the spot it looks at. Furniture is in
// furniture.js, room dressing in dressing.js, the reveal veils and fog edges in reveal.js. Split out of
// board3d.js (issue #77).

import * as THREE from "three";
import { H, inB, isVoid, isWallEdge, K, reg, ROOMS, W } from "../layout.js";
import { exploredCells } from "../shared.js";
import { camera, controls, cutaway, dungeon, MAX_ANISOTROPY, opt, PIT_DEPTH, report, S, SCONCE_TURN, SCONCE_Y, STAIRS_DEPTH, TORCH_GAP, WALL_FULL, WALL_LOW, WALL_T } from "./core.js";
import { box, brick, canvasTex, clear, FLAME, M, rng, unitBox } from "./materials.js";
import { piece, pieces } from "./models.js";
import { assignLights, resetLights, spots } from "./lights.js";
import { addFurniture } from "./furniture.js";
import { dressRooms } from "./dressing.js";
import { fogEdges, liftVeils, noteReveal, warmAt } from "./reveal.js";
import { build } from "./board3d.js";

const FLOOR_TILE_GEO = new THREE.BoxGeometry(1, 0.1, 1);

// ---------- Painted textures ----------
// opt.tex "painted" (the default) dresses the floors and walls in the hand-painted pictures in
// web/models/textures/ instead of the drawn ones (materials.js); "drawn" goes back (the Settings screen's Textures).
// Each picture tiles seamlessly, so it is laid across the floor rather than once per square: the stones run on
// from square to square. A room picture covers 2 by 2 squares and a corridor picture 4 by 4 (its cobbles are
// small), so a square shows one part of it: one material per part (a clone of the texture with its own offset;
// clones share the image, so it is uploaded once), and the floor is one instanced mesh per part. The dark groove
// at each square's edge is painted in, so squares can still be counted. The wall picture is one unit wide and
// one unit tall, which makes its bricks about brick-sized next to a figure. Until the pictures load (or if they
// fail) the drawn textures stay.
const PAINTED = {
  room: { file: "room_floor.jpg", squares: 2 },
  corridor: { file: "corridor_floor.jpg", squares: 4 },
  wall: { file: "wall.jpg" },
};
const painted = {};                       // room / corridor: [material per part]; wall: the texture
function loadPainted() {
  const imgs = new THREE.ImageLoader();
  for (const [kind, { file, squares }] of Object.entries(PAINTED)) {
    imgs.load("models/textures/" + file, img => {
      if (kind === "wall") {
        const t = new THREE.Texture(img);
        t.colorSpace = THREE.SRGBColorSpace;
        t.anisotropy = MAX_ANISOTROPY;
        t.wrapS = t.wrapT = THREE.RepeatWrapping;
        t.needsUpdate = true;
        painted.wall = t;
      } else {
        const tex = canvasTex(img.width, img.height, (g, w, h) => {
          g.drawImage(img, 0, 0, w, h);
          g.strokeStyle = "rgba(10,8,6,.8)"; g.lineWidth = Math.round(w / squares * .024);
          for (let i = 0; i <= squares; i++) {
            const p = i * w / squares;
            g.beginPath(); g.moveTo(p, 0); g.lineTo(p, h); g.moveTo(0, p); g.lineTo(w, p); g.stroke();
          }
        }, true);
        const mats = [];
        // Part (i, j) is the square at x % squares == i, y % squares == j. A box's top face has u along +x and
        // v running from 1 at its north edge to 0 at its south edge, hence the flipped row.
        for (let j = 0; j < squares; j++) for (let i = 0; i < squares; i++) {
          const t = tex.clone();
          t.repeat.set(1 / squares, 1 / squares);
          t.offset.set(i / squares, (squares - 1 - j) / squares);
          mats.push(new THREE.MeshStandardMaterial({ map: t, roughness: M[kind].roughness }));
        }
        painted[kind] = mats;
      }
      if (opt.tex === "painted") build();
    }, undefined, () => report("Could not load the painted texture " + file + "; the drawn one stays."));
  }
}

// ---------- Dungeon section builders ----------
function buildFloors(open, isStairs, pits, paint, mtx) {
  const cells = { room: [], corridor: [] };
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++)
    if (!isVoid(x, y) && open(x, y) && !isStairs(x, y) && !pits.has(K(x, y))) cells[reg(x, y) ? "room" : "corridor"].push([x, y]);
  const tile = FLOOR_TILE_GEO;
  for (const [kind, list] of Object.entries(cells)) {
    if (!list.length) continue;
    if (paint && painted[kind]) {
      const P = PAINTED[kind].squares, parts = painted[kind].map(() => []);
      for (const [x, y] of list) parts[(y % P) * P + (x % P)].push([x, y]);
      parts.forEach((sq, p) => {
        if (!sq.length) return;
        const im = new THREE.InstancedMesh(tile, painted[kind][p], sq.length);
        im.userData.shared = true;
        sq.forEach(([x, y], i) => { mtx.makeTranslation(x + .5, -0.05, y + .5); im.setMatrixAt(i, mtx); });
        im.receiveShadow = true;
        dungeon.add(im);
      });
      continue;
    }
    const im = new THREE.InstancedMesh(tile, M[kind], list.length);
    im.userData.shared = true;
    const r = rng(kind === "room" ? 5 : 6);
    list.forEach(([x, y], i) => {
      mtx.makeRotationY(Math.floor(r() * 4) * Math.PI / 2).setPosition(x + .5, -0.05, y + .5);
      im.setMatrixAt(i, mtx);
    });
    im.receiveShadow = true;
    dungeon.add(im);
  }
}

function buildStairs(st, isKnown) {
  if (!st || !isKnown(st.x, st.y)) return;
  if (pieces.stairs) {
    const m = piece("stairs", 2, STAIRS_DEPTH, 2);
    m.position.add(new THREE.Vector3(st.x + 1, -STAIRS_DEPTH + .02, st.y + 1));
    dungeon.add(m);
    return;
  }
  for (let i = 0; i < 6; i++) {
    const h = 0.1 - i * 0.035;
    const m = box(i % 2 ? M.darkStone : M.stone, 2, 0.1, 1 / 3, st.x + 1, h - 0.1, st.y + (i + .5) / 3);
    m.castShadow = false;
  }
  box(M.darkStone, 2.04, 0.18, 0.06, st.x + 1, -0.04, st.y + 0.03);
}

function buildWallsAndRock(open, isRock, doors, secret, WH, mtx) {
  const posts = new Set();
  const edgeSeen = (d, x, y) => {
    const a = d === "V" ? [x - 1, y] : [x, y - 1];
    return open(...a) || open(x, y);
  };
  const wallMats = [M.wall, M.wall, M.wallTop, M.wallTop, M.wall, M.wall];
  const segs = [];
  for (const d of ["V", "H"]) {
    for (let y = 0; y < H + (d === "H" ? 1 : 0); y++) for (let x = 0; x < W + (d === "V" ? 1 : 0); x++) {
      const key = `${d}:${x}:${y}`;
      if (!edgeSeen(d, x, y)) continue;
      if (key in doors) { addDoor(d, x, y, doors[key], WH, secret.has(key)); posts.add(K(x, y)); posts.add(d === "V" ? K(x, y + 1) : K(x + 1, y)); continue; }
      if (!isWallEdge(d, x, y)) continue;
      segs.push([d, x, y]);
      posts.add(K(x, y)); posts.add(d === "V" ? K(x, y + 1) : K(x + 1, y));
    }
  }
  const q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
  if (segs.length) {
    const im = new THREE.InstancedMesh(unitBox, wallMats, segs.length);
    segs.forEach(([d, x, y], i) => {
      if (d === "V") { s.set(WALL_T, WH, 1); p.set(x, WH / 2, y + .5); } else { s.set(1, WH, WALL_T); p.set(x + .5, WH / 2, y); }
      im.setMatrixAt(i, mtx.compose(p, q, s));
      cutaway.push({ im, i, x: p.x, z: p.z, sx: s.x, sz: s.z, full: WH, low: WALL_LOW, h: WH });
    });
    im.castShadow = true; im.receiveShadow = true;
    dungeon.add(im);
  }
  if (posts.size) {
    const im = new THREE.InstancedMesh(unitBox, M.post, posts.size);
    s.set(0.24, WH + 0.04, 0.24);
    [...posts].forEach((k, i) => {
      const [x, y] = k.split(",").map(Number);
      im.setMatrixAt(i, mtx.compose(p.set(x, (WH + .04) / 2, y), q, s));
      cutaway.push({ im, i, x, z: y, sx: .24, sz: .24, full: WH + .04, low: WALL_LOW + .04, h: WH + .04 });
    });
    im.castShadow = true; im.receiveShadow = true;
    dungeon.add(im);
  }
  const near = (x, y) => [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [-1, -1], [1, -1], [-1, 1]].some(([dx, dy]) => open(x + dx, y + dy));
  const rocks = [];
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (isRock(x, y) && near(x, y)) rocks.push([x, y]);
  if (rocks.length) {
    const im = new THREE.InstancedMesh(unitBox, M.rock, rocks.length);
    s.set(1, WH - 0.02, 1);
    rocks.forEach(([x, y], i) => {
      im.setMatrixAt(i, mtx.compose(p.set(x + .5, (WH - .02) / 2, y + .5), q, s));
      cutaway.push({ im, i, x: x + .5, z: y + .5, sx: 1, sz: 1, full: WH - .02, low: WALL_LOW - .02, h: WH - .02 });
    });
    im.castShadow = true; im.receiveShadow = true;
    dungeon.add(im);
  }
}

function buildProps(open, isKnown, isRock) {
  for (const f of Object.values(S.furniture || {})) if (isKnown(f.x, f.y)) addFurniture(f, open, isRock);
  for (const b of Object.values(S.blocked || {})) if (isKnown(b.x, b.y)) rubble(b.x, b.y, 0.55, 40 + b.x * 7 + b.y);
  for (const t of Object.values(S.traps || {})) if (isKnown(t.x, t.y)) addTrap(t);
  for (const k of S.looseCeiling || []) {
    const [lx, ly] = k.split(",").map(Number);
    if (isKnown(lx, ly)) looseStones(lx, ly);
  }
  if (S.mine && S.mine.x != null && isKnown(S.mine.x, S.mine.y)) addMine(S.mine.x, S.mine.y);
  for (const tr of (S.board && S.board.transitions) || []) {
    if (!isKnown(tr.x, tr.y)) continue;
    const isPortal = tr.kind === "portal";
    const ringGeo = isPortal ? new THREE.TorusGeometry(0.34, 0.05, 8, 24) : new THREE.BoxGeometry(0.84, 0.08, 0.84);
    const ringMat = new THREE.MeshStandardMaterial({
      color: isPortal ? "#5cb8ff" : "#b8964c",
      emissive: isPortal ? "#2b78d4" : "#3a2a10",
      emissiveIntensity: isPortal ? 0.9 : 0.3,
      roughness: isPortal ? 0.3 : 0.7,
    });
    const m = new THREE.Mesh(ringGeo, ringMat);
    if (isPortal) m.rotation.x = Math.PI / 2;
    m.position.set(tr.x + 0.5, isPortal ? 0.06 : 0.04, tr.y + 0.5);
    dungeon.add(m);
  }
}

function buildTorches(open, isRock, isStairs, doors) {
  const under = new Set();
  for (const f of Object.values(S.furniture || {})) for (let y = f.y; y < f.y + (f.h || 1); y++) for (let x = f.x; x < f.x + (f.w || 1); x++) under.add(K(x, y));
  const walls = (x, y) => [
    ["H", x, y, x + .5, y + WALL_T / 2, 0, x, y - 1], ["V", x, y, x + WALL_T / 2, y + .5, Math.PI / 2, x - 1, y],
    ["V", x + 1, y, x + 1 - WALL_T / 2, y + .5, -Math.PI / 2, x + 1, y], ["H", x, y + 1, x + .5, y + 1 - WALL_T / 2, Math.PI, x, y + 1]];
  const solid = ([d, ex, ey, , , , ox, oy]) => !(`${d}:${ex}:${ey}` in doors) && (isWallEdge(d, ex, ey) || isRock(ox, oy) || !inB(ox, oy));
  const roomKnown = rects => rects.some(([x1, y1, x2, y2]) => {
    for (let y = y1; y <= y2; y++) for (let x = x1; x <= x2; x++) if (open(x, y)) return true;
    return false;
  });
  const lit = new Set();
  if (opt.torches) {
    let i = 0;
    const torch = (x, z, base, dist) => spots.push({ x, y: 1.5, z, color: "#ffa24a", base, dist, phase: (i++) * 1.7, t0: warmAt(x, z) });
    const sconceOn = (x, y, sides) => {
      const w = walls(x, y).find((e, j) => sides.includes(j) && solid(e));
      if (w) { sconce(w[3], w[4], w[5]); lit.add(w.slice(0, 3).join(":")); }
      return !!w;
    };
    for (const rects of Object.values(ROOMS)) {
      if (!rects.length || !roomKnown(rects)) continue;
      let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
      for (const [rx1, ry1, rx2, ry2] of rects) {
        if (rx1 < x1) x1 = rx1;
        if (ry1 < y1) y1 = ry1;
        if (rx2 > x2) x2 = rx2;
        if (ry2 > y2) y2 = ry2;
      }
      const w = x2 - x1 + 1, h = y2 - y1 + 1;
      torch((x1 + x2 + 1) / 2, (y1 + y2 + 1) / 2, 6, Math.max(7, Math.hypot(w, h) + 3));
      const mid = (a, b) => [...Array(b - a + 1).keys()].map(n => a + n).sort((p, q) => Math.abs(p - (a + b) / 2) - Math.abs(q - (a + b) / 2));
      const tries = [...mid(x1, x2).map(x => [x, y1, 0]), ...mid(y1, y2).map(y => [x1, y, 1]), ...mid(y1, y2).map(y => [x2, y, 2]), ...mid(x1, x2).map(x => [x, y2, 3])];
      const at = tries.find(([x, y, side]) => !under.has(K(x, y)) && sconceOn(x, y, [side]));
      if (at && opt.gfx !== "light") {
        const sp = spots[spots.length - 1], [x, y, side] = at, w = walls(x, y)[side];
        sp.x += (w[3] - sp.x) * TORCH_PULL; sp.z += (w[4] - sp.z) * TORCH_PULL; sp.y = TORCH_PULL_Y;
      }
    }
    const lights = [];
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      if (reg(x, y) || !open(x, y) || isStairs(x, y)) continue;
      if (lights.some(([lx, ly]) => Math.max(Math.abs(lx - x), Math.abs(ly - y)) < TORCH_GAP)) continue;
      lights.push([x, y]);
      if (opt.gfx !== "light") torch(x + .5, y + .5, 3, 6);
      sconceOn(x, y, [0, 1, 2, 3]);
    }
  }
  return { under, walls, solid, roomKnown, lit };
}

function buildDungeon() {
  clear(dungeon);
  flames.length = 0;
  resetLights();
  cutaway.length = 0;
  if (!S) return;
  const WH = opt.walls === "low" ? WALL_LOW : WALL_FULL;
  const paint = opt.tex === "painted";
  const wallTex = paint && painted.wall ? painted.wall : brick;
  M.wall.map = M.post.map = wallTex;
  wallTex.repeat.set(1, WH / (wallTex === brick ? 0.5 : 1));
  const known = exploredCells(S, opt.all);
  const isKnown = (x, y) => !known || known.has(K(x, y));
  const rock = new Set((S.board && S.board.rock) || []);
  const isRock = (x, y) => rock.has(K(x, y));
  const open = (x, y) => inB(x, y) && isKnown(x, y) && !isRock(x, y);
  const doors = S.doors || {};
  const secret = new Set(S.secretFound || []);
  const st = S.board && S.board.stairs;
  const isStairs = (x, y) => st && x >= st.x && x < st.x + 2 && y >= st.y && y < st.y + 2;
  const pits = new Set(Object.values(S.traps || {}).filter(t => t.kind === "pit" && t.sprung).map(t => K(t.x, t.y)));
  const fresh = noteReveal(isKnown);
  fogEdges(isKnown, isRock);

  const mtx = new THREE.Matrix4();
  buildFloors(open, isStairs, pits, paint, mtx);
  buildStairs(st, isKnown);
  buildWallsAndRock(open, isRock, doors, secret, WH, mtx);
  buildProps(open, isKnown, isRock);
  const roomInfo = buildTorches(open, isRock, isStairs, doors);
  dressRooms({ ...roomInfo, isStairs, doors });
  assignLights();
  if (fresh) liftVeils(fresh);
}

// A door on edge (d, x, y): posts each side (from the wall pass), a lintel when walls are tall, and a wooden
// panel that is closed in the gap or swung open against the wall. A found secret door (secret) is a slab of the
// wall's stone instead (the secret_door model), so it still looks like what it was.
function addDoor(d, x, y, state, WH, secret = false) {
  const g = new THREE.Group();
  const vert = d === "V";
  g.position.set(vert ? x : x + .5, 0, vert ? y + .5 : y);
  if (vert) g.rotation.y = Math.PI / 2;     // local x runs along the edge
  dungeon.add(g);
  cutaway.push({ group: g, x: g.position.x, z: g.position.z, full: 1, low: WALL_LOW / WH, h: 1 });
  const ph = Math.min(WH, 0.85) - 0.02;
  if (opt.walls !== "low") {
    if (pieces.door_frame) g.add(piece("door_frame", 1.08, WH, WALL_T + 0.06));
    else box(M.darkWood, 1, 0.12, WALL_T + 0.04, 0, WH - 0.12, 0, g);
  }
  const panel = new THREE.Group();
  panel.position.set(-0.4, 0, 0);           // the hinge
  g.add(panel);
  const kind = secret ? "secret_door" : "door";
  if (pieces[kind]) {
    const m = piece(kind, 0.78, ph, secret ? 0.14 : 0.08);
    m.position.x += 0.39;
    panel.add(m);
  } else doorPanel(panel, ph, secret);
  if (state === "open") {
    // Swing into the room side if there is one, else to the south / east.
    const a = vert ? [x - 1, y] : [x, y - 1];
    const into = reg(...a) && !reg(x, y) ? -1 : 1;
    panel.rotation.y = -into * Math.PI / 2 * 0.92;
  }
  if (!state) g.traverse(o => { if (o.material) { o.material = o.material.clone(); o.material.transparent = true; o.material.opacity = .35; } });
}
// A wall torch (the torch model) with its back on a wall face at (x, z), turned by rot (0 faces south). It hides
// while the cutaway has lowered the wall in front of the camera, and with low walls, so it never floats.
function sconce(x, z, rot) {
  if (!pieces.torch || opt.walls === "low") return;
  const g = new THREE.Group();
  g.position.set(x, SCONCE_Y, z);
  g.rotation.y = rot;
  // The torch model was made side-on: its wall plate is at its -x end, the arm along +x. SCONCE_TURN puts the
  // arm out into the room (playtest, 2 Dec 2026: unturned it ran along the wall; a full quarter turn left it
  // angled). Then it moves out until its rearmost point just touches the wall.
  const m = piece("torch", .36, .36, .36, true), turn = new THREE.Group();
  turn.rotation.y = SCONCE_TURN;
  turn.add(m);
  const hx = pieces.torch.size.x * m.scale.x / 2, hz = pieces.torch.size.z * m.scale.z / 2;
  turn.position.z = hx * Math.abs(Math.sin(SCONCE_TURN)) + hz * Math.abs(Math.cos(SCONCE_TURN));
  g.add(turn);
  dungeon.add(g);
  // The flame's glow (issue #58), where the model's flame is: it hides with the torch.
  const f = new THREE.Sprite(FLAME);
  f.position.copy(flameSpot(g));
  f.userData = { shared: true, size: FLAME_SIZE, phase: flames.length * 2.3 };
  f.scale.setScalar(FLAME_SIZE);
  f.renderOrder = 1;                        // after the walls, so it adds onto them
  g.add(f);
  flames.push(f);
  cutaway.push({ hide: g, x, z, full: 1, low: 0, h: 1 });
}
// The torch flames' glows, rebuilt with the dungeon; draw (board3d.js) flickers them.
const flames = [];
const FLAME_SIZE = .3;
// How far a room's light hangs from the middle (0) towards its wall torch (1), and how high.
const TORCH_PULL = .7, TORCH_PULL_Y = 1.45;
// Where the flame burns, in a sconce's own coordinates: the middle of the torch model's highest points, a little
// down into the fire. Worked out once from the first sconce (every sconce is the same model, turned and moved).
let flameAt = null;
function flameSpot(g) {
  if (flameAt) return flameAt;
  g.updateMatrixWorld(true);
  const toSconce = g.matrixWorld.clone().invert(), m = new THREE.Matrix4(), v = new THREE.Vector3(), pts = [];
  g.traverse(o => {
    if (!o.isMesh) return;
    m.multiplyMatrices(toSconce, o.matrixWorld);
    const p = o.geometry.attributes.position;
    for (let i = 0; i < p.count; i += 5) pts.push(v.fromBufferAttribute(p, i).applyMatrix4(m).clone());
  });
  if (!pts.length) return new THREE.Vector3(0, .2, .1);
  pts.sort((a, b) => b.y - a.y);
  const top = pts.slice(0, Math.max(1, Math.floor(pts.length / 40)));
  flameAt = top.reduce((s, p) => s.add(p), new THREE.Vector3()).divideScalar(top.length);
  flameAt.y -= .05;
  return flameAt;
}
// Each frame: the flames breathe, each at its own pace (not with reduced motion).
function flickerFlames(now, still) {
  for (const f of flames) {
    const k = still ? 1 : .88 + .1 * Math.sin(now / 83 + f.userData.phase) + .05 * Math.sin(now / 29 + f.userData.phase * 2);
    f.scale.set(f.userData.size * k, f.userData.size * k * 1.25, 1);
  }
}

// The plank door drawn here, until the door model loads; a plain stone slab for a secret door.
function doorPanel(panel, ph, secret = false) {
  if (secret) { box(M.stone, 0.78, ph, 0.12, 0.39, 0, 0, panel); return; }
  box(M.wood, 0.78, ph, 0.07, 0.39, 0, 0, panel);
  box(M.iron, 0.78, 0.05, 0.08, 0.39, ph * 0.2, 0, panel);
  box(M.iron, 0.78, 0.05, 0.08, 0.39, ph * 0.75, 0, panel);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.05, 0.012, 6, 12), M.gold);
  ring.position.set(0.66, ph * 0.5, 0.05);
  panel.add(ring);
}

function rubble(x, y, size, seed) {
  const r = rng(seed);
  const g = new THREE.Group();
  g.position.set(x + .5, 0, y + .5);
  dungeon.add(g);
  if (pieces.falling_block) {
    g.rotation.y = Math.floor(r() * 4) * Math.PI / 2;
    g.add(piece("falling_block", .96, size, .96, true));
    return;
  }
  for (let i = 0; i < 9; i++) {
    const s = (.12 + r() * .2) * size / .55;
    const m = new THREE.Mesh(new THREE.DodecahedronGeometry(s, 0), r() < .5 ? M.stone : M.darkStone);
    m.position.set((r() - .5) * .6, s * .7 + (i > 5 ? .2 : 0), (r() - .5) * .6);
    m.rotation.set(r() * 3, r() * 3, r() * 3);
    m.castShadow = true; m.receiveShadow = true;
    g.add(m);
  }
}

// Quest 13's loose ceiling, once a hero has stepped there: a pale patch of dust and a few small stones on the floor.
// Kept low (a figure stands on it, it blocks nothing) and unlike the falling-block tile, which this quest never
// places (Dave, 12 Dec 2026).
let dustMat = null;
function looseStones(x, y) {
  const r = rng(500 + x * 31 + y);
  const g = new THREE.Group();
  g.position.set(x + .5, 0, y + .5);
  dungeon.add(g);
  dustMat = dustMat || new THREE.MeshStandardMaterial({ color: 0xb8ad9c, transparent: true, opacity: .45, roughness: 1, depthWrite: false });
  const dust = new THREE.Mesh(new THREE.CircleGeometry(.38, 20), dustMat);
  dust.rotation.x = -Math.PI / 2;
  dust.position.y = .011;
  dust.receiveShadow = true;
  g.add(dust);
  for (let i = 0; i < 6; i++) {
    const s = .03 + r() * .04;
    const m = new THREE.Mesh(new THREE.DodecahedronGeometry(s, 0), r() < .5 ? M.stone : M.darkStone);
    m.position.set((r() - .5) * .6, s * .6, (r() - .5) * .6);
    m.rotation.set(r() * 3, r() * 3, r() * 3);
    m.castShadow = true; m.receiveShadow = true;
    g.add(m);
  }
}

// Quest 10's mine entrance: a dark shaft mouth in a low timber frame, a heap of gold coins at its lip. Kept flat
// (under 0.1 high) because it is a marker, not furniture: a hero may stand on it.
function addMine(x, y) {
  const g = new THREE.Group();
  g.position.set(x + .5, 0, y + .5);
  dungeon.add(g);
  box(M.pit, .8, .01, .8, 0, .011, 0, g, false);
  for (const [sx, sz, px, pz] of [[.96, .1, 0, -.43], [.96, .1, 0, .43], [.1, .76, -.43, 0], [.1, .76, .43, 0]])
    box(M.wood, sx, .07, sz, px, 0, pz, g, true);
  const r = rng(77 + x * 5 + y);
  const coin = new THREE.CylinderGeometry(.045, .045, .012, 12);
  for (let i = 0; i < 14; i++) {
    const m = new THREE.Mesh(coin, M.gold);
    m.position.set(-.18 + r() * .36, .02 + (i % 3) * .012, .2 + r() * .1);
    m.rotation.set((r() - .5) * .5, r() * 3, (r() - .5) * .5);
    m.castShadow = true;
    g.add(m);
  }
}

function addTrap(t) {
  if (t.kind === "pit" && t.sprung) {           // a hole: the floor tile is missing, with rock walls inside
    const g = new THREE.Group();
    g.position.set(t.x + .5, 0, t.y + .5);
    dungeon.add(g);
    if (pieces.pit) {
      const m = piece("pit", 1, PIT_DEPTH, 1);
      m.position.y += -PIT_DEPTH + .02;
      g.add(m);
      return;
    }
    box(M.pit, 1, .02, 1, 0, -.62, 0, g, false);
    for (const [sx, sz, x, z] of [[1, .06, 0, -.47], [1, .06, 0, .47], [.06, 1, -.47, 0], [.06, 1, .47, 0]]) box(M.pitWall, sx, .6, sz, x, -.6, z, g, false);
    return;
  }
  if (t.kind === "block" && t.sprung) { rubble(t.x, t.y, .7, 90 + t.x * 3 + t.y); return; }
  // A known, unsprung trap (or a trapped chest): a glowing outline on the floor.
  const ring = new THREE.Mesh(new THREE.RingGeometry(.3, .38, 4, 1), M.trap);
  ring.rotation.set(-Math.PI / 2, 0, Math.PI / 4);
  ring.position.set(t.x + .5, .012, t.y + .5);
  dungeon.add(ring);
}

// Cutaway: pieces more than a quarter square in front of the camera's target (toward the camera) ease down to low
// walls, the rest ease back up. Seen from any side, the near walls are low and the far ones full height.
// Returns whether anything is still moving.
const cq = new THREE.Quaternion(), cs = new THREE.Vector3(), cp = new THREE.Vector3(), cm = new THREE.Matrix4();
function updateCutaway() {
  const t = controls.target;
  let dx = camera.position.x - t.x, dz = camera.position.z - t.z;
  const len = Math.hypot(dx, dz) || 1;
  dx /= len; dz /= len;
  const dirty = new Set();
  let moved = false;
  for (const c of cutaway) {
    const front = opt.walls === "cut" && (c.x - t.x) * dx + (c.z - t.z) * dz > 0.25;
    const want = front ? c.low : c.full;
    if (Math.abs(c.h - want) < 1e-3) continue;
    c.h += (want - c.h) * 0.2;
    if (Math.abs(c.h - want) < 2e-3) c.h = want;
    moved = true;
    if (c.hide) { c.hide.visible = c.h > .9; continue; }
    if (c.group) { c.group.scale.y = c.h; continue; }
    c.im.setMatrixAt(c.i, cm.compose(cp.set(c.x, c.h / 2, c.z), cq, cs.set(c.sx, c.h, c.sz)));
    dirty.add(c.im);
  }
  for (const im of dirty) im.instanceMatrix.needsUpdate = true;
  return moved;
}

export { buildDungeon, flames, flickerFlames, loadPainted, painted, updateCutaway };
