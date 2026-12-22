// layout.js: the active board geometry (size, rooms, walls, open edges, void cells, theme), shared by the 2D board,
// 3D view, and phone mini-map. Defaults to the classic 26 x 19 HeroQuest preset (matching hqgm/board.py;
// tests/test_server.py checks the two agree) and switches dynamically via setLayout() whenever game/state.board.layout
// is present. Owns nothing quest specific beyond the board geometry and imports nothing.

const CLASSIC_W = 26, CLASSIC_H = 19;
// Room letter -> its rectangles [x1, y1, x2, y2] (inclusive). Room S is two rectangles.
const CLASSIC_ROOMS = {
  A:[[1,1,4,3]], B:[[5,1,8,3]], C:[[1,4,4,8]], D:[[5,4,8,8]], E:[[9,1,11,5]],
  F:[[14,1,16,5]], G:[[17,1,20,4]], H:[[21,1,24,4]], I:[[17,5,20,8]], J:[[21,5,24,8]],
  K:[[10,7,15,11]],
  L:[[1,10,4,13]], M:[[5,10,6,12]], N:[[7,10,8,12]], O:[[1,14,4,17]], P:[[5,13,8,17]], Q:[[9,13,11,17]],
  R:[[14,13,17,17]], S:[[17,10,20,12],[18,13,20,13]], T:[[21,10,24,13]], U:[[18,14,20,17]], V:[[21,14,24,17]]
};

let W = CLASSIC_W;
let H = CLASSIC_H;
let ROOMS = CLASSIC_ROOMS;
let REGION = [];
let WALLS = new Set();
let OPEN_EDGES = new Set();
let VOID = new Set();
let THEME = "dungeon";
let sig = "";

const K = (x, y) => x + "," + y;
const inB = (x, y) => x >= 0 && y >= 0 && x < W && y < H;
const isVoid = (x, y) => VOID.has(K(x, y));
const isPlayable = (x, y) => inB(x, y) && !VOID.has(K(x, y));
const reg = (x, y) => (inB(x, y) ? REGION[y][x] : undefined);   // undefined off the board

function rebuildRegion() {
  REGION = Array.from({ length: H }, () => Array(W).fill(null));
  for (const [k, rects] of Object.entries(ROOMS)) {
    for (const [x1, y1, x2, y2] of rects) {
      for (let y = Math.max(0, y1); y <= Math.min(H - 1, y2); y++) {
        for (let x = Math.max(0, x1); x <= Math.min(W - 1, x2); x++) {
          REGION[y][x] = k;
        }
      }
    }
  }
  for (const ck of VOID) {
    const [vx, vy] = ck.split(",").map(Number);
    if (inB(vx, vy)) REGION[vy][vx] = null;
  }
}

function setLayout(data) {
  const nextSig = data ? JSON.stringify(data) : "classic";
  if (nextSig === sig) return false;
  sig = nextSig;
  if (!data) {
    W = CLASSIC_W;
    H = CLASSIC_H;
    ROOMS = CLASSIC_ROOMS;
    WALLS = new Set();
    OPEN_EDGES = new Set();
    VOID = new Set();
    THEME = "dungeon";
  } else {
    W = Number(data.width) || CLASSIC_W;
    H = Number(data.height) || CLASSIC_H;
    ROOMS = data.rooms || {};
    WALLS = new Set(data.walls || []);
    OPEN_EDGES = new Set(data.openEdges || []);
    VOID = new Set(data.void || []);
    THEME = data.theme || "dungeon";
  }
  rebuildRegion();
  return true;
}

const layoutSig = () => sig;

// True if the active layout has a wall on edge (d, x, y): V:x:y is the edge between (x-1, y) and (x, y), H:x:y the
// edge between (x, y-1) and (x, y). Outer perimeter and void boundaries are walls; openEdges suppress walls.
function isWallEdge(d, x, y) {
  const ax = d === "V" ? x - 1 : x, ay = d === "V" ? y : y - 1;
  const aPlay = isPlayable(ax, ay), bPlay = isPlayable(x, y);
  if (!aPlay && !bPlay) return false;
  if (aPlay !== bPlay) return true;
  const ek = `${d}:${x}:${y}`;
  if (OPEN_EDGES.has(ek)) return false;
  if (WALLS.has(ek)) return true;
  return REGION[ay][ax] !== REGION[y][x];
}

setLayout(null);

export { CLASSIC_H, CLASSIC_ROOMS, CLASSIC_W, H, inB, isPlayable, isVoid, isWallEdge, K, layoutSig, reg, REGION, ROOMS, setLayout, THEME, W };
