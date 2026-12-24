// editor/canvas.js: Interactive SVG map renderer for the Visual Quest Editor (Phase 4 of issue #24).
// Draws rooms, corridors, void, rock, walls, openEdges, doors, secret doors, stairs, furniture,
// monsters, traps, blocked squares, transitions, and letter markers; emits cell and edge pointer events.

import { ensureLayout, roomsToGrid } from "./model.js";

const CS = 36;
const NS = "http://www.w3.org/2000/svg";
const EDGE_TOOLS = new Set(["door", "secretDoor", "wall", "openEdge"]);

function el(tag, attrs, parent, text) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
  if (text != null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
}

function isWall(lay, grid, voidSet, wallSet, openSet, d, x, y) {
  const w = lay.width, h = lay.height;
  const ax = d === "V" ? x - 1 : x, ay = d === "V" ? y : y - 1;
  const aPlay = ax >= 0 && ay >= 0 && ax < w && ay < h && !voidSet.has(`${ax},${ay}`);
  const bPlay = x >= 0 && y >= 0 && x < w && y < h && !voidSet.has(`${x},${y}`);
  if (!aPlay && !bPlay) return false;
  if (aPlay !== bPlay) return true;
  const ek = `${d}:${x}:${y}`;
  if (openSet.has(ek)) return false;
  if (wallSet.has(ek)) return true;
  return grid[ay][ax] !== grid[y][x];
}

function renderCanvas(svg, z, monMeta, selected = null) {
  const lay = ensureLayout(z);
  const w = lay.width, h = lay.height;
  const grid = roomsToGrid(z);
  const voidSet = new Set(lay.void || []);
  const rockSet = new Set(z.rock || []);
  const wallSet = new Set(lay.walls || []);
  const openSet = new Set(lay.openEdges || []);

  svg.innerHTML = "";
  svg.setAttribute("viewBox", `0 0 ${w * CS} ${h * CS}`);
  svg.setAttribute("width", String(w * CS));
  svg.setAttribute("height", String(h * CS));

  // 1. Floor cells
  const floorG = el("g", {}, svg);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const ck = `${x},${y}`;
      let fill = grid[y][x] ? "#e2d4b5" : "#9c9589";
      if (rockSet.has(ck)) fill = "#4e3f47";
      if (voidSet.has(ck)) fill = "#141110";
      el("rect", { x: x * CS, y: y * CS, width: CS, height: CS, fill, stroke: "#00000033", "stroke-width": 1 }, floorG);
    }
  }

  // Room labels
  for (const [rid, rects] of Object.entries(lay.rooms || {})) {
    if (!rects.length) continue;
    const [x1, y1] = rects[0];
    el("text", { x: x1 * CS + 4, y: y1 * CS + 12, fill: "#7a664c", "font-size": 10, "font-weight": 700 }, floorG, rid);
  }

  // 2. Stairs, furniture, blocked, traps, transitions
  const featG = el("g", {}, svg);
  if (z.stairs) {
    const sx = z.stairs.x * CS, sy = z.stairs.y * CS;
    el("rect", { x: sx + 2, y: sy + 2, width: CS * 2 - 4, height: CS * 2 - 4, fill: "#7a7062", stroke: "#2b221c", "stroke-width": 2 }, featG);
    for (let i = 1; i < 6; i++)
      el("line", { x1: sx + 4, y1: sy + i * CS * 2 / 6, x2: sx + CS * 2 - 4, y2: sy + i * CS * 2 / 6, stroke: "#2b221c", "stroke-width": 1.5 }, featG);
  }
  for (const f of z.furniture || []) {
    const fw = (f.w || 1) * CS, fh = (f.h || 1) * CS;
    el("rect", { x: f.x * CS + 3, y: f.y * CS + 3, width: fw - 6, height: fh - 6, rx: 3, fill: f.t === "chest" ? "#8b5a2b" : "#6c5748", stroke: "#241b15", "stroke-width": 1.5 }, featG);
    el("text", { x: f.x * CS + fw / 2, y: f.y * CS + fh / 2 + 3, "text-anchor": "middle", fill: "#f6ecd8", "font-size": 9 }, featG, f.t.slice(0, 7));
  }
  for (const b of z.blocked || []) {
    const bx = b.x * CS, by = b.y * CS;
    el("rect", { x: bx + 2, y: by + 2, width: CS - 4, height: CS - 4, fill: "#3e3535", stroke: "#181313", "stroke-width": 1.5 }, featG);
    el("path", { d: `M${bx + 6} ${by + 6}L${bx + CS - 6} ${by + CS - 6}M${bx + CS - 6} ${by + 6}L${bx + 6} ${by + CS - 6}`, stroke: "#9c9090", "stroke-width": 2.5 }, featG);
  }
  for (const t of z.traps || []) {
    el("rect", { x: t.x * CS + 5, y: t.y * CS + 5, width: CS - 10, height: CS - 10, rx: 3, fill: "rgba(210,90,30,.28)", stroke: "#e06c38", "stroke-width": 1.5, "stroke-dasharray": "4 2" }, featG);
    el("text", { x: t.x * CS + CS / 2, y: t.y * CS + CS / 2 + 3, "text-anchor": "middle", fill: "#ffbe96", "font-size": 9, "font-weight": 700 }, featG, (t.kind || "T").slice(0, 3).toUpperCase());
  }
  for (const tr of z.transitions || []) {
    const tx = tr.x * CS, ty = tr.y * CS;
    if (tr.kind === "portal") {
      el("circle", { cx: tx + CS / 2, cy: ty + CS / 2, r: CS * 0.36, fill: "#1c2b4a", stroke: "#69b7ff", "stroke-width": 2.5 }, featG);
    } else {
      el("rect", { x: tx + 3, y: ty + 3, width: CS - 6, height: CS - 6, rx: 3, fill: "#5a4d3f", stroke: "#e5bf62", "stroke-width": 2 }, featG);
    }
    el("text", { x: tx + CS / 2, y: ty + CS / 2 + 3, "text-anchor": "middle", fill: "#fff", "font-size": 8, "font-weight": 700 }, featG, tr.toZone.slice(0, 5));
  }

  // 3. Walls and openEdges
  const wallG = el("g", {}, svg);
  const wPath = [];
  for (let y = 0; y < h; y++) for (let x = 0; x <= w; x++) if (isWall(lay, grid, voidSet, wallSet, openSet, "V", x, y)) wPath.push(`M${x * CS} ${y * CS}V${(y + 1) * CS}`);
  for (let y = 0; y <= h; y++) for (let x = 0; x < w; x++) if (isWall(lay, grid, voidSet, wallSet, openSet, "H", x, y)) wPath.push(`M${x * CS} ${y * CS}H${(x + 1) * CS}`);
  if (wPath.length) el("path", { d: wPath.join(""), stroke: "#8a1f2d", "stroke-width": 4, "stroke-linecap": "square", fill: "none" }, wallG);

  const oPath = [];
  for (const ek of openSet) {
    const [d, xs, ys] = ek.split(":");
    const ex = Number(xs), ey = Number(ys);
    oPath.push(d === "V" ? `M${ex * CS} ${ey * CS}V${(ey + 1) * CS}` : `M${ex * CS} ${ey * CS}H${(ex + 1) * CS}`);
  }
  if (oPath.length) el("path", { d: oPath.join(""), stroke: "#5bc0eb", "stroke-width": 3, "stroke-dasharray": "5 4", fill: "none" }, wallG);

  // 4. Doors & Secret Doors
  for (const [group, fill] of [["doors", "#9a6328"], ["secretDoors", "#2b6a8b"]]) {
    for (const d of z[group] || []) {
      const stroke = d.false ? "#e05a5a" : (d.search === false ? "#d8a8ff" : "#1a120d");
      const dash = (d.false || d.search === false) ? "3 2" : "";
      const attrs = d.d === "V"
        ? { x: d.x * CS - 4, y: d.y * CS + 6, width: 8, height: CS - 12, rx: 2, fill, stroke, "stroke-width": 1.6 }
        : { x: d.x * CS + 6, y: d.y * CS - 4, width: CS - 12, height: 8, rx: 2, fill, stroke, "stroke-width": 1.6 };
      if (dash) attrs["stroke-dasharray"] = dash;
      el("rect", attrs, wallG);
    }
  }

  // 5. EscapeTo, Teleport, Hero Start Squares, Monsters & Letter Markers
  const topG = el("g", {}, svg);
  if (Array.isArray(z.escapeTo) && z.escapeTo.length === 2) {
    const [ex, ey] = z.escapeTo;
    el("rect", { x: ex * CS + 3, y: ey * CS + 3, width: CS - 6, height: CS - 6, rx: 4, fill: "#3e2259", stroke: "#c78cff", "stroke-width": 2 }, topG);
    el("text", { x: ex * CS + CS / 2, y: ey * CS + CS / 2 + 3, "text-anchor": "middle", fill: "#f2dcff", "font-size": 8, "font-weight": 800 }, topG, "ESC");
  }
  for (const [num, pos] of Object.entries(z.teleport || {})) {
    if (!Array.isArray(pos) || pos.length !== 2) continue;
    const [tx, ty] = pos;
    el("rect", { x: tx * CS + 4, y: ty * CS + 4, width: CS - 8, height: CS - 8, rx: 4, fill: "#18444d", stroke: "#5dd9e8", "stroke-width": 1.5 }, topG);
    el("text", { x: tx * CS + CS / 2, y: ty * CS + CS / 2 + 4, "text-anchor": "middle", fill: "#d6fbff", "font-size": 10, "font-weight": 800 }, topG, num);
  }
  for (let i = 0; i < (z.start || []).length; i++) {
    const [hx, hy] = z.start[i];
    const cx = hx * CS + CS / 2, cy = hy * CS + CS / 2;
    el("circle", { cx, cy, r: CS * 0.36, fill: "#285943", stroke: "#8fe3b4", "stroke-width": 2 }, topG);
    el("text", { x: cx, y: cy + 4, "text-anchor": "middle", fill: "#eafff2", "font-size": 10, "font-weight": 800 }, topG, `S${i + 1}`);
  }
  for (const m of z.monsters || []) {
    const cx = m.x * CS + CS / 2, cy = m.y * CS + CS / 2;
    const abbr = (monMeta && monMeta[m.t] && monMeta[m.t].abbr) || m.t.slice(0, 2).toUpperCase();
    const fill = m.statue === "asleep" ? "#6d747d" : (m.name ? "#a62b5a" : "#b83232");
    el("circle", { cx, cy, r: CS * 0.38, fill, stroke: m.name ? "#f0cf78" : "#220c0c", "stroke-width": 2 }, topG);
    el("text", { x: cx, y: cy + 4, "text-anchor": "middle", fill: "#fff", "font-size": 10, "font-weight": 700 }, topG, abbr);
  }
  for (const [letter, pos] of Object.entries(z.letters || {})) {
    el("text", { x: pos[0] * CS + CS - 9, y: pos[1] * CS + 13, fill: "#1b55d6", "font-size": 12, "font-weight": 800 }, topG, letter);
  }
  if (selected) {
    if (selected.kind === "door" || selected.kind === "secretDoor") {
      const attrs = selected.d === "V"
        ? { x: selected.x * CS - 6, y: selected.y * CS + 3, width: 12, height: CS - 6, rx: 3 }
        : { x: selected.x * CS + 3, y: selected.y * CS - 6, width: CS - 6, height: 12, rx: 3 };
      el("rect", { ...attrs, fill: "rgba(240, 207, 120, 0.25)", stroke: "#f0cf78", "stroke-width": 2.5, "pointer-events": "none" }, topG);
    } else {
      const sw = (selected.w || 1) * CS, sh = (selected.h || 1) * CS;
      el("rect", {
        x: selected.x * CS + 1.5,
        y: selected.y * CS + 1.5,
        width: sw - 3,
        height: sh - 3,
        rx: 4,
        fill: "rgba(240, 207, 120, 0.16)",
        stroke: "#f0cf78",
        "stroke-width": 2.5,
        "stroke-dasharray": "5 3",
        "pointer-events": "none",
      }, topG);
    }
  }
}

function hitTest(svg, clientX, clientY, w, h, tool) {
  const rect = svg.getBoundingClientRect();
  const px = (clientX - rect.left) * (w * CS / rect.width);
  const py = (clientY - rect.top) * (h * CS / rect.height);
  const cx = Math.max(0, Math.min(w - 1, Math.floor(px / CS)));
  const cy = Math.max(0, Math.min(h - 1, Math.floor(py / CS)));
  const fx = px / CS - cx, fy = py / CS - cy;
  const dists = [
    ["V", cx, cy, fx],
    ["V", cx + 1, cy, 1 - fx],
    ["H", cx, cy, fy],
    ["H", cx, cy + 1, 1 - fy],
  ];
  dists.sort((a, b) => a[3] - b[3]);
  const [d, ex, ey, edgeDist] = dists[0];
  if (EDGE_TOOLS.has(tool)) return { kind: "edge", d, x: ex, y: ey, cellX: cx, cellY: cy };
  return { kind: "cell", x: cx, y: cy, nearEdge: edgeDist < 0.22 ? { d, x: ex, y: ey } : null };
}

export { CS, EDGE_TOOLS, hitTest, renderCanvas };
