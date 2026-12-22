// board3d/dressing.js: room dressing (DECOR_MODELS), only for show: hangings on the walls and a heap in a corner of
// rooms with no furniture, the same in a room every time. Split out of board3d.js (issue #77).

import * as THREE from "three";
import { K, reg, ROOMS } from "../layout.js";
import { cutaway, DECOR_MODELS, dungeon, opt, WALL_FULL } from "./core.js";
import { rng } from "./materials.js";
import { decorModels } from "./models.js";

// Rooms the heroes have seen that have no furniture look bare, so each gets a piece or two of DECOR_MODELS: one
// or two hangings on its walls (two in a room of 12 squares or more), never on a door, a torch's wall or right
// beside a door, at least two squares apart; and in about half of them a heap of skulls tucked into a free
// corner (not on the stairway; a room with the stairway is dressed too, the stairs are not furniture). The choice is seeded from the room's letter, so a room looks the same every time it is drawn (and on
// every computer). Dressing is only for show: it is not in game/state and takes up no square; the corner heap
// sits in the corner's back quarter, behind where a figure's base stands.
function hashStr(s) { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; }
function dressRooms({ under, walls, solid, roomKnown, lit, isStairs, doors }) {
  const ids = Object.keys(DECOR_MODELS).filter(k => decorModels[k]).sort();
  const hang = ids.filter(k => DECOR_MODELS[k].wall), heaps = ids.filter(k => !DECOR_MODELS[k].wall);
  if (!ids.length) return;
  for (const [room, rects] of Object.entries(ROOMS)) {
    if (!rects.length || !roomKnown(rects)) continue;
    let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    const cells = [];
    for (const [a, b, c, d] of rects) {
      if (a < x1) x1 = a;
      if (b < y1) y1 = b;
      if (c > x2) x2 = c;
      if (d > y2) y2 = d;
      for (let y = b; y <= d; y++) for (let x = a; x <= c; x++) if (reg(x, y) === room) cells.push([x, y]);
    }
    if (!cells.length || cells.some(([x, y]) => under.has(K(x, y)))) continue;
    const r = rng(hashStr("decor:" + room));
    // Wall spots: the room's solid wall edges, not a torch's and not next to a door along the same wall.
    const nearDoor = ([d, ex, ey]) => (d === "H" ? [[ex - 1, ey], [ex + 1, ey]] : [[ex, ey - 1], [ex, ey + 1]])
      .some(([a, b]) => `${d}:${a}:${b}` in doors);
    const spotsFree = [];
    for (const [x, y] of cells) for (const w of walls(x, y)) {
      if (reg(w[6], w[7]) === room || !solid(w) || lit.has(w.slice(0, 3).join(":")) || nearDoor(w)) continue;
      spotsFree.push(w);
    }
    if (hang.length && opt.walls !== "low") {
      const want = cells.length >= 12 ? 2 : 1, used = [], kinds = [...hang];
      for (let n = 0; n < want && spotsFree.length && kinds.length; n++) {
        const pick = spotsFree.filter(w => used.every(u => Math.hypot(u[3] - w[3], u[4] - w[4]) >= 2));
        if (!pick.length) break;
        const w = pick[Math.floor(r() * pick.length)];
        const kind = kinds.splice(Math.floor(r() * kinds.length), 1)[0];
        used.push(w);
        hangDecor(kind, w[3], w[4], w[5]);
      }
    }
    const corners = [[x1, y1, -1, -1], [x2, y1, 1, -1], [x1, y2, -1, 1], [x2, y2, 1, 1]]
      .filter(([x, y]) => reg(x, y) === room && !isStairs(x, y));
    if (heaps.length && corners.length && r() < .5) {
      const [cx, cy, sx, sy] = corners[Math.floor(r() * corners.length)];
      heapDecor(heaps[Math.floor(r() * heaps.length)], cx + .5 + sx * .26, cy + .5 + sy * .26, r() * Math.PI * 2);
    }
  }
}
// A copy of decor model t, `height` tall at its own proportions, centred on the origin at floor level. Returns it
// with its depth (front to back, after turning a model made side-on so its thin side is the depth).
function decorCopy(t) {
  const { root, size, center } = decorModels[t];
  const k = DECOR_MODELS[t].height / size.y;
  const m = root.clone();
  m.scale.setScalar(k);
  m.position.set(-center.x * k, -(center.y - size.y / 2) * k, -center.z * k);
  const g = new THREE.Group();
  g.add(m);
  const sideOn = size.x < size.z * .7;      // thinner across than deep: made side-on
  if (sideOn) g.rotation.y = Math.PI / 2;
  return { g, depth: (sideOn ? size.x : size.z) * k };
}
// A hanging (banner, chains, shield) with its back on the wall face at (x, z), turned by rot (0 faces south), its
// top just under the wall's top. Like the wall torches it hides while the cutaway has lowered its wall.
function hangDecor(t, x, z, rot) {
  const { g: m, depth } = decorCopy(t);
  const g = new THREE.Group();
  g.position.set(x, Math.max(.05, WALL_FULL - .08 - DECOR_MODELS[t].height), z);
  g.rotation.y = rot;
  m.position.z = depth / 2 + .005;
  g.add(m);
  g.userData.decor = t;
  dungeon.add(g);
  cutaway.push({ hide: g, x, z, full: 1, low: 0, h: 1 });
}
// A heap (skulls and candles) standing at (x, z), turned by rot.
function heapDecor(t, x, z, rot) {
  const { g } = decorCopy(t);
  g.position.set(x, 0, z);
  g.rotation.y += rot;
  g.userData.decor = t;
  dungeon.add(g);
}

export { dressRooms };
