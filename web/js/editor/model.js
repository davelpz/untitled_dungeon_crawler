// editor/model.js: Pure quest-editing helpers for the Visual Quest Editor (Phase 4 of issue #24).
// Owns creating/mutating quest JSON (single-zone and multi-zone), converting painted room cells to
// compact rectangles, toggling walls/doors/openEdges/void/rock, and placing/erasing entities.
// Imports nothing from the DOM or server.

import { CLASSIC_H, CLASSIC_ROOMS, CLASSIC_W } from "../layout.js";

const K = (x, y) => `${x},${y}`;

function blankQuest() {
  return {
    id: 100,
    name: "New Custom Quest",
    goal: "Defeat the monsters in the dungeon.",
    parchment: "Brave heroes, step into the unknown.",
    layout: {
      width: 14,
      height: 10,
      theme: "dungeon",
      rooms: {
        R1: [[1, 1, 4, 4]],
        R2: [[6, 1, 10, 4]],
      },
    },
    stairs: { x: 1, y: 1 },
    rock: [],
    doors: [
      { key: "V:5:2", d: "V", x: 5, y: 2 },
      { key: "V:6:2", d: "V", x: 6, y: 2 },
    ],
    blocked: [],
    furniture: [],
    monsters: [
      { id: "m1", t: "goblin", x: 8, y: 2 },
    ],
    traps: [],
    letters: {},
    notes: {},
    wandering: "goblin",
    win: { killed: "all", home: false },
    reward: { gold: 200, split: true },
  };
}

function isMultiZone(q) {
  return !!(q && q.zones && typeof q.zones === "object" && Object.keys(q.zones).length > 0);
}

function zoneIds(q) {
  return isMultiZone(q) ? Object.keys(q.zones) : ["main"];
}

function activeZone(q, zoneId) {
  if (!isMultiZone(q)) return q;
  return q.zones[zoneId] || q.zones[Object.keys(q.zones)[0]];
}

// Ensure a zone has an explicit editable layout (converting classic quests on edit if needed).
function ensureLayout(z) {
  if (!z.layout) {
    z.layout = {
      width: CLASSIC_W,
      height: CLASSIC_H,
      theme: "dungeon",
      rooms: JSON.parse(JSON.stringify(CLASSIC_ROOMS)),
    };
  }
  if (!z.layout.rooms) z.layout.rooms = {};
  if (!z.layout.theme) z.layout.theme = "dungeon";
  return z.layout;
}

function promoteToMultiZone(q) {
  if (isMultiZone(q)) return q;
  const zoneKeys = ["layout", "stairs", "start", "rock", "doors", "secretDoors", "blocked",
    "furniture", "monsters", "traps", "letters", "notes", "escapeTo", "teleport", "transitions"];
  const z1 = { name: "Floor 1" };
  for (const k of zoneKeys) {
    if (k in q) {
      z1[k] = q[k];
      delete q[k];
    }
  }
  if (!z1.transitions) z1.transitions = [];
  q.startZone = "floor_1";
  q.zones = { floor_1: z1 };
  return q;
}

function addZone(q) {
  promoteToMultiZone(q);
  let n = Object.keys(q.zones).length + 1;
  while (q.zones[`floor_${n}`]) n++;
  const zid = `floor_${n}`;
  q.zones[zid] = {
    name: `Floor ${n}`,
    layout: { width: 14, height: 10, theme: "dungeon", rooms: { R1: [[1, 1, 4, 4]] } },
    rock: [],
    doors: [],
    blocked: [],
    furniture: [],
    monsters: [],
    traps: [],
    letters: {},
    notes: {},
    transitions: [],
  };
  return zid;
}

function deleteZone(q, zid) {
  if (!isMultiZone(q)) return null;
  const ids = Object.keys(q.zones);
  if (ids.length <= 1) return ids[0];
  delete q.zones[zid];
  const next = Object.keys(q.zones)[0];
  if (q.startZone === zid) q.startZone = next;
  for (const z of Object.values(q.zones)) {
    if (z.transitions) z.transitions = z.transitions.filter(t => t.toZone !== zid);
  }
  return next;
}

// Convert room rectangles into a 2D grid of room ids (or null for corridor).
function roomsToGrid(z) {
  const lay = ensureLayout(z);
  const grid = Array.from({ length: lay.height }, () => Array(lay.width).fill(null));
  for (const [rid, rects] of Object.entries(lay.rooms || {})) {
    for (const [x1, y1, x2, y2] of rects) {
      for (let y = Math.max(0, y1); y <= Math.min(lay.height - 1, y2); y++) {
        for (let x = Math.max(0, x1); x <= Math.min(lay.width - 1, x2); x++) {
          grid[y][x] = rid;
        }
      }
    }
  }
  return grid;
}

// Compress a 2D grid back into minimal horizontal-merged rectangles per room id.
function gridToRooms(grid) {
  const h = grid.length, w = h ? grid[0].length : 0;
  const byRoom = {};
  for (let y = 0; y < h; y++) {
    let x = 0;
    while (x < w) {
      const rid = grid[y][x];
      if (!rid) { x++; continue; }
      let x2 = x;
      while (x2 + 1 < w && grid[y][x2 + 1] === rid) x2++;
      if (!byRoom[rid]) byRoom[rid] = [];
      const prev = byRoom[rid].find(r => r[0] === x && r[2] === x2 && r[3] === y - 1);
      if (prev) prev[3] = y;
      else byRoom[rid].push([x, y, x2, y]);
      x = x2 + 1;
    }
  }
  return byRoom;
}

function setCellRoom(z, x, y, roomId) {
  const lay = ensureLayout(z);
  if (x < 0 || y < 0 || x >= lay.width || y >= lay.height) return;
  const grid = roomsToGrid(z);
  grid[y][x] = roomId || null;
  lay.rooms = gridToRooms(grid);
  // Clear void/rock on painted floor cells.
  const ck = K(x, y);
  if (lay.void) lay.void = lay.void.filter(v => v !== ck);
  if (z.rock) z.rock = z.rock.filter(v => v !== ck);
}

function setCellVoid(z, x, y, on) {
  const lay = ensureLayout(z);
  const ck = K(x, y);
  const set = new Set(lay.void || []);
  if (on) {
    set.add(ck);
    const grid = roomsToGrid(z);
    grid[y][x] = null;
    lay.rooms = gridToRooms(grid);
    eraseAt(z, x, y);
  } else {
    set.delete(ck);
  }
  if (set.size) lay.void = [...set].sort();
  else delete lay.void;
}

function setCellRock(z, x, y, on) {
  const ck = K(x, y);
  const set = new Set(z.rock || []);
  if (on) {
    set.add(ck);
    eraseAt(z, x, y);
  } else {
    set.delete(ck);
  }
  z.rock = [...set].sort();
}

function toggleEdge(z, kind, d, x, y) {
  const lay = ensureLayout(z);
  const key = `${d}:${x}:${y}`;
  if (kind === "door" || kind === "secretDoor") {
    const field = kind === "door" ? "doors" : "secretDoors";
    if (!z[field]) z[field] = [];
    const idx = z[field].findIndex(item => item.key === key);
    if (idx >= 0) z[field].splice(idx, 1);
    else z[field].push({ key, d, x, y });
    return;
  }
  const field = kind === "wall" ? "walls" : "openEdges";
  const other = kind === "wall" ? "openEdges" : "walls";
  const set = new Set(lay[field] || []);
  if (set.has(key)) set.delete(key);
  else {
    set.add(key);
    if (lay[other]) lay[other] = lay[other].filter(k => k !== key);
  }
  if (set.size) lay[field] = [...set].sort();
  else delete lay[field];
}

function nextId(list, prefix) {
  const used = new Set((list || []).map(item => item.id));
  let n = 1;
  while (used.has(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
}

function setStairs(z, x, y) {
  z.stairs = { x, y };
}

function placeMonster(z, x, y, type, name = "") {
  if (!z.monsters) z.monsters = [];
  z.monsters = z.monsters.filter(m => !(m.x === x && m.y === y));
  const rec = { id: nextId(z.monsters, "m"), t: type, x, y };
  if (name && name.trim()) rec.name = name.trim();
  z.monsters.push(rec);
}

function placeFurniture(z, x, y, type, w = 1, h = 1) {
  if (!z.furniture) z.furniture = [];
  z.furniture = z.furniture.filter(f => !(f.x === x && f.y === y));
  z.furniture.push({ id: nextId(z.furniture, "fn"), t: type, x, y, w: Number(w) || 1, h: Number(h) || 1 });
}

function toggleBlocked(z, x, y) {
  if (!z.blocked) z.blocked = [];
  const idx = z.blocked.findIndex(b => b.x === x && b.y === y);
  if (idx >= 0) z.blocked.splice(idx, 1);
  else z.blocked.push({ id: nextId(z.blocked, "b"), x, y });
}

function placeTrap(z, x, y, kind) {
  if (!z.traps) z.traps = [];
  const idx = z.traps.findIndex(t => t.x === x && t.y === y);
  if (idx >= 0) z.traps.splice(idx, 1);
  else z.traps.push({ x, y, kind });
}

function placeTransition(z, x, y, toZone, toX, toY, kind, label) {
  if (!z.transitions) z.transitions = [];
  z.transitions = z.transitions.filter(t => !(t.x === x && t.y === y));
  const id = nextId(z.transitions, "tr");
  z.transitions.push({
    id,
    x,
    y,
    toZone,
    to: [[Number(toX) || 1, Number(toY) || 1]],
    kind: kind || "stairs",
    label: (label && label.trim()) || `Go to ${toZone}`,
  });
}

function placeLetterNote(z, x, y, letter, kind, gold, text) {
  const L = (letter || "A").trim().toUpperCase().slice(0, 2);
  if (!L) return;
  if (!z.letters) z.letters = {};
  if (!z.notes) z.notes = {};
  z.letters[L] = [x, y];
  const note = { kind: kind || "treasure", text: (text && text.trim()) || "You discover something of interest." };
  if (Number(gold) > 0) note.gold = Number(gold);
  z.notes[L] = note;
}

function eraseAt(z, x, y) {
  const ck = K(x, y);
  if (z.monsters) z.monsters = z.monsters.filter(m => !(m.x === x && m.y === y));
  if (z.furniture) z.furniture = z.furniture.filter(f => !(x >= f.x && x < f.x + (f.w || 1) && y >= f.y && y < f.y + (f.h || 1)));
  if (z.blocked) z.blocked = z.blocked.filter(b => !(b.x === x && b.y === y));
  if (z.traps) z.traps = z.traps.filter(t => !(t.x === x && t.y === y));
  if (z.transitions) z.transitions = z.transitions.filter(t => !(t.x === x && t.y === y));
  if (z.rock) z.rock = z.rock.filter(v => v !== ck);
  if (z.letters) {
    for (const [L, pos] of Object.entries(z.letters)) {
      if (pos[0] === x && pos[1] === y) {
        delete z.letters[L];
        if (z.notes) delete z.notes[L];
      }
    }
  }
}

function resizeZone(z, newW, newH) {
  const lay = ensureLayout(z);
  const w = Math.max(4, Math.min(50, Number(newW) || lay.width));
  const h = Math.max(4, Math.min(40, Number(newH) || lay.height));
  const oldGrid = roomsToGrid(z);
  lay.width = w;
  lay.height = h;
  const nextGrid = Array.from({ length: h }, (_, y) =>
    Array.from({ length: w }, (__, x) => (oldGrid[y] && oldGrid[y][x]) || null));
  lay.rooms = gridToRooms(nextGrid);
  const inBounds = (x, y) => x >= 0 && y >= 0 && x < w && y < h;
  const edgeOk = ek => {
    const [d, xs, ys] = ek.split(":");
    const ex = Number(xs), ey = Number(ys);
    return d === "V" ? (ex >= 0 && ex <= w && ey >= 0 && ey < h) : (ex >= 0 && ex < w && ey >= 0 && ey <= h);
  };
  if (lay.void) lay.void = lay.void.filter(ck => inBounds(...ck.split(",").map(Number)));
  if (lay.walls) lay.walls = lay.walls.filter(edgeOk);
  if (lay.openEdges) lay.openEdges = lay.openEdges.filter(edgeOk);
  if (z.rock) z.rock = z.rock.filter(ck => inBounds(...ck.split(",").map(Number)));
  if (z.doors) z.doors = z.doors.filter(d => edgeOk(d.key));
  if (z.secretDoors) z.secretDoors = z.secretDoors.filter(d => edgeOk(d.key));
  if (z.monsters) z.monsters = z.monsters.filter(m => inBounds(m.x, m.y));
  if (z.furniture) z.furniture = z.furniture.filter(f => inBounds(f.x, f.y) && inBounds(f.x + (f.w || 1) - 1, f.y + (f.h || 1) - 1));
  if (z.blocked) z.blocked = z.blocked.filter(b => inBounds(b.x, b.y));
  if (z.traps) z.traps = z.traps.filter(t => inBounds(t.x, t.y));
  if (z.transitions) z.transitions = z.transitions.filter(t => inBounds(t.x, t.y));
  if (z.stairs && !inBounds(z.stairs.x + 1, z.stairs.y + 1)) z.stairs = { x: 0, y: 0 };
}

export {
  activeZone,
  addZone,
  blankQuest,
  deleteZone,
  ensureLayout,
  eraseAt,
  isMultiZone,
  placeFurniture,
  placeLetterNote,
  placeMonster,
  placeTrap,
  placeTransition,
  promoteToMultiZone,
  resizeZone,
  roomsToGrid,
  setCellRock,
  setCellRoom,
  setCellVoid,
  setStairs,
  toggleBlocked,
  toggleEdge,
  zoneIds,
};
