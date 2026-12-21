// shared.js: Pure utility helpers shared across board/, board3d/, phone/, and title/.
// Imports only layout.js (no DOM side effects, no Three.js, no game state globals), so any module can import it.
import { H, K, reg, W } from "./layout.js";

// Active 4-slot equipment order and display labels (docs/GDD.md section 5).
const EQUIP_SLOTS = [
  ["mainHand", "Main Hand"],
  ["offHand", "Off-Hand"],
  ["body", "Body"],
  ["accessory", "Accessory"],
];

const slugify = name => String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
const cap = s => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
const portraitSrc = id => `portraits/${slugify(id)}.webp`;

// Portrait src + fallback for a monster (named bosses fall back to their base type portrait).
function monsterPortrait(m) {
  const t = (m && m.t) || "";
  const own = m && m.name ? slugify(m.name) : "";
  return {
    src: `portraits/${own || slugify(t)}.webp`,
    fb: own ? `portraits/${slugify(t)}.webp` : "",
  };
}

// Normalized GDD v1.4 attributes for a hero, monster, or ally (with legacy field fallbacks).
function figureStats(fig) {
  if (!fig) return { hp: 0, maxHp: 0, movement: 0, accuracy: 0, power: 1, evasion: 10, armor: 0 };
  const hp = fig.hp ?? fig.body ?? 0;
  const maxHp = fig.maxHp ?? fig.maxBody ?? hp;
  return {
    hp,
    maxHp,
    movement: fig.movement ?? fig.move ?? 0,
    accuracy: fig.accuracy ?? 0,
    power: fig.power ?? fig.attack ?? 1,
    evasion: fig.evasion ?? 10,
    armor: typeof fig.armor === "number" ? fig.armor : 0,
  };
}

// Map unnamed monsters of duplicated types to 1..N in deterministic id order (skips ghosts and named bosses).
function numberMonsters(list) {
  const arr = Array.isArray(list) ? list : Object.values(list || {});
  const byType = new Map();
  for (const m of arr) {
    if (!m || m.ghost || m.name) continue;
    if (!byType.has(m.t)) byType.set(m.t, []);
    byType.get(m.t).push(m);
  }
  const nums = new Map();
  for (const group of byType.values()) {
    if (group.length < 2) continue;
    group.sort((a, b) => String(a.id).localeCompare(String(b.id)));
    group.forEach((m, i) => nums.set(m.id, i + 1));
  }
  return nums;
}

// Monster phrase in a sentence: "Balur", "the Witch Lord", "the Orc", or "Goblin 2" when numbered.
function monsterPhrase(m, typeName, num = 0) {
  const base = typeName || (m && m.t) || "monster";
  if (m && m.name) return m.titled ? `the ${m.name}` : m.name;
  return num ? `${base} ${num}` : `the ${base}`;
}

// Reconstruct a square path from an options `prev` map, from `from` (exclusive) to `to` (inclusive).
function pathTo(prev, from, to) {
  const out = [];
  let k = to;
  while (k && k !== from && out.length < 99) {
    out.unshift(k);
    k = prev[k];
  }
  return out;
}

// Explored squares set for fog-of-war (or null when everything is visible).
function exploredCells(state, showAll = false) {
  if (!state || !Array.isArray(state.seenCells) || showAll) return null;
  const out = new Set(state.seenCells);
  const rooms = state.rooms || {};
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const r = reg(x, y);
    if (r && rooms[r]) out.add(K(x, y));
  }
  const st = state.board && state.board.stairs;
  if (st) for (const [dx, dy] of [[0, 0], [1, 0], [0, 1], [1, 1]]) out.add(K(st.x + dx, st.y + dy));
  return out;
}

function reducedMotion() {
  try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) { return false; }
}

// Radial glow canvas shared by 3D torches and title screen braziers (no Three.js dependency).
function glowCanvas(stops, size = 64) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d"), half = size / 2;
  const gr = g.createRadialGradient(half, half, 0, half, half, half);
  for (const [offset, color] of stops) gr.addColorStop(offset, color);
  g.fillStyle = gr;
  g.fillRect(0, 0, size, size);
  return c;
}

// Single capture-phase fallback handler for portrait <img> elements with data-fb and/or data-abbr.
let fallbackInstalled = false;
function installPortraitFallback(root = document) {
  if (fallbackInstalled) return;
  fallbackInstalled = true;
  root.addEventListener("error", e => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement)) return;
    if (img.dataset.fb) {
      img.src = img.dataset.fb;
      img.dataset.fb = "";
    } else if (img.dataset.abbr !== undefined) {
      const span = document.createElement("span");
      span.className = "init";
      span.textContent = img.dataset.abbr || "?";
      img.replaceWith(span);
    }
  }, true);
}

export {
  cap,
  EQUIP_SLOTS,
  exploredCells,
  figureStats,
  glowCanvas,
  installPortraitFallback,
  monsterPhrase,
  monsterPortrait,
  numberMonsters,
  pathTo,
  portraitSrc,
  reducedMotion,
  slugify,
};
