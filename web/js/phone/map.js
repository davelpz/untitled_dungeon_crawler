// phone/map.js: the mini map on the phone (issue #106, step 3), in the look of the approved "Moving on the mini map"
// mockup: the part of the dungeon around the hero, drawn from game/state, with the floors painted like the 3D board's
// (web/models/textures), the walls in blood red, and every figure as its portrait. On my turn it is where the hero
// walks (gold squares, the path dotted to the one picked), opens doors, jumps or disarms a trap, moves an escorted
// ally, and picks a monster to attack. Off turn it is a map to look at.
//
// What it owns: the map's markup (an SVG, built as a string like the other screens) and the view's arithmetic (which
// squares show, zoom steps, keeping the hero in view). What it does not: send anything or keep state (main.js walks,
// pans and zooms, from data-act on the map's parts), or decide what is allowed. The gold squares, doors, jumps and
// attacks come from S.options.turn (hqgm/rules/options.py), the same lists the big screen draws; what is drawn is only
// what game/state holds, so the fog hides what the heroes have not seen (the quest map never reaches a browser).
import { CS, esc, exploredSet, FURN_LABEL, HERO_META, hpOf, K, knownTraps, maxHpOf, parseDoor, reg, S, TOPT, TRAP_NAME, W, H } from "../board/core.js";
import { isVoid, isWallEdge } from "../layout.js";
import { pathTo, portraitSrc } from "../shared.js";
import { heroArt, icon, monsterArt } from "./art.js";


const ZOOMS = [6, 8, 10, 13, 18, 26];            // how many squares wide the view is, closest first
const xy = k => k.split(",").map(Number);

// What the heroes have seen, as a box in map units with a square of margin (the whole board when there is no fog):
// the view stays over it, so the map never shows a sea of black beside the start room.
function knownBox() {
  const known = exploredSet();
  let x0 = 0, y0 = 0, x1 = W, y1 = H;
  if (known && known.size) {
    x0 = W; y0 = H; x1 = 0; y1 = 0;
    for (const k of known) { const [x, y] = xy(k); x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x + 1); y1 = Math.max(y1, y + 1); }
  }
  return { x0: (x0 - 1) * CS, y0: (y0 - 1) * CS, x1: (x1 + 1) * CS, y1: (y1 + 1) * CS };
}
// The view: {cx, cy} its middle in squares, ``zoom`` an index in ZOOMS. Returns the SVG viewBox for a box of ``aspect``
// (height over width), kept over what the heroes have seen (centred on it when the view is bigger).
function viewBox(view, aspect) {
  const squares = view.zoom === ZOOMS.length - 1 ? Math.max(ZOOMS[view.zoom], W, H) : ZOOMS[view.zoom];
  const w = squares * CS, h = w * aspect, k = knownBox();
  let x = view.cx * CS - w / 2, y = view.cy * CS - h / 2;
  x = w >= k.x1 - k.x0 ? (k.x0 + k.x1 - w) / 2 : Math.max(k.x0, Math.min(k.x1 - w, x));
  y = h >= k.y1 - k.y0 ? (k.y0 + k.y1 - h) / 2 : Math.max(k.y0, Math.min(k.y1 - h, y));
  return { x, y, w, h };
}
// A view that shows the hero, a little above the middle (the turn's panel sits under the map).
function viewOn(fig, zoom = 1) { return { cx: fig.x + 0.5, cy: fig.y + 0.5, zoom }; }
// Whether a square is well inside the view (not in its outer fifth), so a walking hero is followed only near the edge.
function inView(view, aspect, x, y) {
  const b = viewBox(view, aspect), m = 0.2;
  const px = (x + 0.5) * CS, py = (y + 0.5) * CS;
  return px > b.x + b.w * m && px < b.x + b.w * (1 - m) && py > b.y + b.h * m && py < b.y + b.h * (1 - m);
}

// ---------- the parts ----------
function floors(known) {
  const out = [];
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (isVoid(x, y) || (known && !known.has(K(x, y)))) continue;
    const room = reg(x, y);
    out.push(`<rect x="${x * CS}" y="${y * CS}" width="${CS}" height="${CS}" fill="url(#${room ? "mfRoom" : "mfCorr"})"/>`);
    if (room) out.push(`<rect x="${x * CS}" y="${y * CS}" width="${CS}" height="${CS}" fill="rgba(255,190,110,.10)"/>`);
    out.push(`<rect x="${x * CS + 0.5}" y="${y * CS + 0.5}" width="${CS - 1}" height="${CS - 1}" fill="none" stroke="rgba(0,0,0,.35)"/>`);
  }
  return out.join("");
}
// Walls only where a known square touches them (a wall of the fog stays in the fog).
function walls(known) {
  const seen = (x, y) => !known || known.has(K(x, y));
  const d = [];
  for (let y = 0; y < H; y++) for (let x = 0; x <= W; x++) if (isWallEdge("V", x, y) && (seen(x - 1, y) || seen(x, y))) d.push(`M${x * CS} ${y * CS}V${(y + 1) * CS}`);
  for (let y = 0; y <= H; y++) for (let x = 0; x < W; x++) if (isWallEdge("H", x, y) && (seen(x, y - 1) || seen(x, y))) d.push(`M${x * CS} ${y * CS}H${(x + 1) * CS}`);
  const p = d.join("");
  return `<path d="${p}" fill="none" stroke="#0b0806" stroke-width="${CS * 0.22}" stroke-linecap="square"/>`
    + `<path d="${p}" fill="none" stroke="#7e1d2a" stroke-width="${CS * 0.11}" stroke-linecap="square"/>`;
}
function stairs() {
  const st = S.board && S.board.stairs;
  if (!st) return "";
  const x = st.x * CS, y = st.y * CS, lines = [];
  for (let i = 1; i < 6; i++) lines.push(`M${x + 5} ${y + i * CS * 2 / 6}H${x + CS * 2 - 5}`);
  return `<rect x="${x + 3}" y="${y + 3}" width="${CS * 2 - 6}" height="${CS * 2 - 6}" rx="4" fill="#5d544a" stroke="#2a221c" stroke-width="2"/>`
    + `<path d="${lines.join("")}" stroke="#2a221c" stroke-width="2.5"/>`;
}
function transitions() {
  const list = (S.board && S.board.transitions) || [];
  return list.map(tr => {
    const x = tr.x * CS, y = tr.y * CS;
    if (tr.kind === "portal") {
      return `<circle cx="${x + CS / 2}" cy="${y + CS / 2}" r="${CS * 0.36}" fill="#1c2b4a" stroke="#69b7ff" stroke-width="2.5"><title>${esc(tr.label || tr.toZone)}</title></circle>`;
    }
    return `<rect x="${x + 4}" y="${y + 4}" width="${CS - 8}" height="${CS - 8}" rx="4" fill="#5a4d3f" stroke="#d9b45a" stroke-width="2"><title>${esc(tr.label || tr.toZone)}</title></rect>`;
  }).join("");
}
function furniture() {
  return Object.values(S.furniture || {}).map(f => {
    const x = f.x * CS, y = f.y * CS, w = f.w * CS, h = f.h * CS, chest = f.t === "chest";
    const lbl = FURN_LABEL[f.t] || f.t, tall = h > w, room = (tall ? h : w) - 10;
    const fs = Math.max(7, Math.min(12, room / (lbl.length * 0.56)));
    const tx = x + w / 2, ty = y + h / 2;
    return `<g><rect x="${x + 4}" y="${y + 5}" width="${w - 8}" height="${h - 10}" rx="3" fill="${chest ? "#8b5a2b" : "#5e4a3c"}" stroke="#2b1a0e" stroke-width="2"/>`
      + (chest ? `<path d="M${x + 4} ${y + h * 0.45}H${x + w - 4}" stroke="#e8c25a" stroke-width="2"/>`
        : `<text x="${tx}" y="${ty + fs * 0.35}" text-anchor="middle" font-size="${fs.toFixed(1)}" font-weight="700" fill="#f2ebdb"${tall ? ` transform="rotate(-90 ${tx} ${ty})"` : ""}>${esc(lbl)}</text>`)
      + `<title>${esc(lbl)}</title></g>`;
  }).join("");
}
function blocked() {
  return Object.values(S.blocked || {}).map(b => {
    const x = b.x * CS, y = b.y * CS;
    return `<rect x="${x + 1}" y="${y + 1}" width="${CS - 2}" height="${CS - 2}" fill="#3e3535" stroke="#1e1818" stroke-width="2"/>`
      + `<path d="M${x + 7} ${y + 7}L${x + CS - 7} ${y + CS - 7}M${x + CS - 7} ${y + 7}L${x + 7} ${y + CS - 7}" stroke="#8d8282" stroke-width="3"/>`;
  }).join("");
}
// Known traps; one the hero can disarm now is a target (data-act "maptrap").
function traps(to) {
  const disarm = new Set(((to && to.disarm) || []).map(t => K(t.x, t.y)));
  return knownTraps().map(t => {
    const x = t.x * CS, y = t.y * CS, can = disarm.has(K(t.x, t.y));
    const tap = can ? ` data-act="maptrap" data-k="${K(t.x, t.y)}" class="hot"` : "";
    if (t.kind === "pit" && t.sprung) return `<g${tap}><rect x="${x + 3}" y="${y + 3}" width="${CS - 6}" height="${CS - 6}" rx="4" fill="#120c0a" stroke="#5b3a26" stroke-width="3"/><title>A sprung pit</title></g>`;
    if (t.kind === "block" && t.sprung) return `<g><rect x="${x + 1}" y="${y + 1}" width="${CS - 2}" height="${CS - 2}" fill="#6b625a" stroke="#2a2420" stroke-width="2"/><title>Fallen stone</title></g>`;
    if (t.kind === "chest") return `<g${tap}><circle cx="${x + CS - 9}" cy="${y + 9}" r="8" fill="#c2410c" stroke="#2b1a0e" stroke-width="1.5"/><text x="${x + CS - 9}" y="${y + 13}" text-anchor="middle" font-size="12" font-weight="800" fill="#fff">!</text><title>A trapped chest</title></g>`;
    const mark = t.kind === "pit" ? "PIT" : t.kind === "spear" ? "\u2191" : "\u25bc";
    return `<g${tap}><rect x="${x + 4}" y="${y + 4}" width="${CS - 8}" height="${CS - 8}" rx="4" fill="rgba(194,65,12,.18)" stroke="${can ? "#f0cf78" : "#e0603a"}" stroke-width="${can ? 3 : 2}" stroke-dasharray="5 3"/>`
      + `<text x="${x + CS / 2}" y="${y + CS / 2 + 5}" text-anchor="middle" font-size="14" font-weight="800" fill="#ffb08a">${mark}</text><title>${esc(TRAP_NAME[t.kind] || "A trap")}</title></g>`;
  }).join("");
}
// Doors the heroes know; one the hero can open now is gold-edged and a target (data-act "mapdoor"). ``hot``: only those
// (drawn again over the figures, since the hero standing beside a door would cover half of it), else only the others.
function doors(to, hot) {
  const can = new Set((to && to.doors) || []), secret = new Set(S.secretFound || []);
  return Object.keys(S.doors || {}).map(parseDoor).map(d => {
    const st = S.doors[d.key], vert = d.d === "V";
    const cx = vert ? d.x * CS : (d.x + 0.5) * CS, cy = vert ? (d.y + 0.5) * CS : d.y * CS;
    const w = vert ? CS * 0.34 : CS - 6, h = vert ? CS - 6 : CS * 0.34;
    if (st === "open") return hot ? "" : `<rect x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" fill="none" stroke="#8b5a2b" stroke-width="2" stroke-dasharray="3 3"/>`;
    const open = st === "closed" && can.has(d.key);
    if (open !== hot) return "";
    const bands = [0.3, 0.7].map(k => vert ? `M${cx - w / 2} ${cy - h / 2 + h * k}H${cx + w / 2}` : `M${cx - w / 2 + w * k} ${cy - h / 2}V${cy + h / 2}`).join("");
    return `<g${open ? ` data-act="mapdoor" data-key="${esc(d.key)}" class="hot"` : ""}>`
      + (open ? `<rect x="${cx - CS / 2}" y="${cy - CS / 2}" width="${CS}" height="${CS}" fill="transparent"/>` : "")
      + `<rect x="${cx - w / 2}" y="${cy - h / 2}" width="${w}" height="${h}" rx="2" fill="${secret.has(d.key) ? "#8d867e" : "#8b5a2b"}" stroke="${open ? "#f0cf78" : "#2b1a0e"}" stroke-width="${open ? 3 : 2}"/>`
      + `<path d="${bands}" stroke="#3a2412" stroke-width="2"/><title>${open ? "Open this door" : "A closed door"}</title></g>`;
  }).join("");
}

// A figure as its portrait in a ring. ``ring``: the ring's color; ``glow``: the active hero; ``body``: a Body bar.
let clipN = 0;
function token(fig, art, ring, { glow = false, body = null, gone = false, act = "" } = {}) {
  const cx = (fig.x + 0.5) * CS, cy = (fig.y + 0.5) * CS, r = CS * 0.43, id = `mc${clipN++}`;
  const img = art.src ? `<image href="${esc(art.src)}"${art.alt ? ` data-alt="${esc(art.alt)}"` : ""} x="${cx - r * 1.16}" y="${cy - r + r * 0.04}" width="${r * 2.32}" height="${r * 2.32}" preserveAspectRatio="xMidYMin slice" clip-path="url(#${id})"${gone ? ' filter="url(#mGrey)"' : ""}/>` : "";
  const bar = body ? `<rect x="${cx - 10}" y="${cy + r - 3}" width="20" height="6" rx="3" fill="#0b0806"/>`
    + `<rect x="${cx - 9}" y="${cy + r - 2}" width="${18 * Math.max(0, body[0]) / Math.max(1, body[1])}" height="4" rx="2" fill="#6fae6a"/>` : "";
  return `<g${act}${gone ? ' opacity=".6"' : ""}><clipPath id="${id}"><circle cx="${cx}" cy="${cy}" r="${r}"/></clipPath>`
    + (glow ? `<circle cx="${cx}" cy="${cy}" r="${r + 5}" fill="none" stroke="rgba(255,243,201,.9)" stroke-width="3"/><circle cx="${cx}" cy="${cy}" r="${r + 9}" fill="none" stroke="rgba(240,207,120,.35)" stroke-width="5"/>` : "")
    + `<circle cx="${cx}" cy="${cy + 2}" r="${r}" fill="rgba(0,0,0,.6)"/>`
    + `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${art.color || "#555"}"/>${img}`
    + `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${ring}" stroke-width="2.5"/>${bar}<title>${esc(art.name || "")}</title></g>`;
}
function figures(to, picked) {
  const near = new Set((to && to.near) || []);
  const strike = S.turn && ((S.turn.actionsLeft ?? (!S.turn.actionDone ? 1 : 0)) > 0 || (S.turn.freeAttacks || 0) > 0 || (to && to.again));
  const out = [];
  for (const m of Object.values(S.monsters || {})) {
    const hot = to && strike && near.has(m.id);
    const ring = picked === m.id ? "#f0cf78" : hot ? "#ff5a4f" : "#7a2a2a";
    out.push(token(m, monsterArt(m), ring, { body: [hpOf(m), maxHpOf(m) || 1], act: hot ? ` data-act="maptarget" data-mid="${esc(m.id)}" class="hot"` : "" }));
  }
  for (const a of Object.values(S.allies || {})) {
    const art = { src: portraitSrc(a.id), color: a.color || "#8a6d1f", name: a.name || a.id };
    out.push(token(a, art, "#d9b25a", { gone: a.alive === false, body: a.alive === false ? null : [hpOf(a), maxHpOf(a) || 1] }));
  }
  const order = (S.order || Object.keys(S.heroes || {})).filter(id => S.heroes[id] && !S.heroes[id].escaped);
  for (const id of order) {
    const h = S.heroes[id], m = HERO_META[id] || {};
    if (h.x == null) continue;
    out.push(token(h, heroArt(id), m.color || "#d9b25a", { glow: S.phase === "heroes" && S.active === id && h.alive, gone: !h.alive }));
  }
  return out.join("");
}

// Where the hero (or the escorted ally) can go, and the path to the square picked; the squares a trap can be jumped to.
function reach(to, pick) {
  if (!to) return "";
  const out = [];
  const r = to.ally && to.ally.ends && to.ally.ends.length ? to.ally : to.move;
  const who = to.ally && to.ally.ends && to.ally.ends.length ? (S.allies || {})[to.ally.id] : S.heroes[S.active];
  if (r && who) {
    for (const k of r.ends) {
      const [x, y] = xy(k), on = pick && pick.k === k;
      out.push(`<rect x="${x * CS + 3}" y="${y * CS + 3}" width="${CS - 6}" height="${CS - 6}" rx="6" fill="${on ? "rgba(240,207,120,.85)" : "rgba(240,200,100,.30)"}" stroke="${on ? "#fff3c9" : "#f0cf78"}" stroke-width="${on ? 2 : 1.5}" data-act="mappick" data-k="${k}" class="hot"/>`);
    }
    if (pick && pick.kind !== "jump" && r.ends.includes(pick.k)) {
      const steps = pathTo(r.prev, K(who.x, who.y), pick.k);
      const pts = [[who.x, who.y], ...steps.map(xy)].map(([x, y]) => `${(x + 0.5) * CS},${(y + 0.5) * CS}`).join(" ");
      const [px, py] = xy(pick.k);
      out.push(`<polyline points="${pts}" fill="none" stroke="#fff3c9" stroke-width="3" stroke-dasharray="1 7" stroke-linecap="round" pointer-events="none"/>`);
      out.push(`<text x="${(px + 0.5) * CS}" y="${(py + 0.5) * CS + CS * 0.15}" text-anchor="middle" font-size="${CS * 0.4}" font-weight="800" fill="#2a1d06" pointer-events="none">${steps.length}</text>`);
    }
  }
  for (const j of to.jumps || []) {
    const [x, y] = j.to, on = pick && pick.kind === "jump" && pick.k === K(x, y);
    out.push(`<rect x="${x * CS + 4}" y="${y * CS + 4}" width="${CS - 8}" height="${CS - 8}" rx="6" fill="${on ? "rgba(110,150,240,.8)" : "rgba(79,127,217,.33)"}" stroke="#8fb0ff" stroke-width="2" stroke-dasharray="4 3" data-act="mapjump" data-trap="${j.trap.join(",")}" data-to="${x},${y}" class="hot"/>`);
  }
  return out.join("");
}

// The map's SVG for the view. ``pick``: the square or thing picked ({kind: walk|ally|jump, k} or {kind: door|trap|
// monster, ...}); ``mine``: it is my turn (the gold squares and targets show).
function mapSvg(view, aspect, pick, mine) {
  clipN = 0;
  const known = exploredSet(), to = mine ? TOPT() : null;
  const b = viewBox(view, aspect);
  return `<svg class="minimap" viewBox="${b.x} ${b.y} ${b.w} ${b.h}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="The dungeon around your hero">
    <defs>
      <pattern id="mfRoom" patternUnits="userSpaceOnUse" width="${CS * 2}" height="${CS * 2}"><image href="models/textures/room_floor.jpg" width="${CS * 2}" height="${CS * 2}"/></pattern>
      <pattern id="mfCorr" patternUnits="userSpaceOnUse" width="${CS * 4}" height="${CS * 4}"><image href="models/textures/corridor_floor.jpg" width="${CS * 4}" height="${CS * 4}"/></pattern>
      <filter id="mGrey"><feColorMatrix type="saturate" values="0"/></filter>
    </defs>
    <rect x="${-CS}" y="${-CS}" width="${(W + 2) * CS}" height="${(H + 2) * CS}" fill="#09070b"/>
    ${floors(known)}${stairs()}${transitions()}${furniture()}${blocked()}${traps(to)}
    ${reach(to, pick && ["walk", "ally", "jump"].includes(pick.kind) ? pick : null)}
    ${walls(known)}${doors(to, false)}${figures(to, pick && pick.kind === "monster" ? pick.mid : null)}${doors(to, true)}
  </svg>`;
}

// What the panel under the map says about the square or thing picked, and the button that does it.
function pickPanel(pick, busy) {
  const t = S.turn || {}, to = TOPT() || {};
  if (!pick) {
    const hint = t.allyRoll != null ? "Tap a gold square to move your companion there."
      : (to.move && to.move.ends.length) ? "Tap a gold square to walk there."
      : "No more movement left this turn.";
    return `<div class="panel pick idle">${icon("boot", 22, "#c9bca6")}<span>${hint}</span></div>`;
  }
  const btn = (label, act, cls = "brass") => `<button type="button" class="btn ${cls} go" data-act="${act}" ${busy ? "disabled" : ""}>${label}</button>`;
  if (pick.kind === "walk" || pick.kind === "ally") {
    const r = pick.kind === "ally" ? to.ally : to.move;
    const who = pick.kind === "ally" ? (S.allies || {})[to.ally.id] : S.heroes[S.active];
    const n = r && who ? pathTo(r.prev, K(who.x, who.y), pick.k).length : 0;
    const budget = pick.kind === "ally" ? (t.allyLeft || 0) : ((t.moveLeft || 0) + (t.freeSteps || 0) || (r && r.steps) || 0);
    const left = budget - n;
    return `<div class="panel pick"><span class="num">${n}</span><div class="pt"><b>${pick.kind === "ally" ? "Move your companion here" : `Walk ${n} square${n === 1 ? "" : "s"}`}</b>
      <small>${left > 0 ? `${left} left after` : "That ends your move"}</small></div>${btn("Walk", "mapwalk")}</div>`;
  }
  if (pick.kind === "jump") {
    return `<div class="panel pick"><span class="num jump">${icon("next", 20, "#fff")}</span><div class="pt"><b>Jump the trap</b>
      <small>2 squares of your move. 2–6 on d6 clears; 1 triggers it.</small></div>${btn("Jump", "mapgo")}</div>`;
  }
  if (pick.kind === "trap") {
    const tr = ((S.traps || {})[pick.k]) || {};
    return `<div class="panel pick"><span class="num trap">${icon("tool", 20, "#fff")}</span><div class="pt"><b>Disarm the ${esc(TRAP_NAME[tr.kind] || "trap")}</b>
      <small>1 Action (d6 check).${(TOPT() || {}).jumps && TOPT().jumps.length ? " Or tap a blue square to jump it." : ""}</small></div>${btn("Disarm", "mapgo")}</div>`;
  }
  return "";
}

// The Map screen. ``view``: main.js's view {cx, cy, zoom}; ``aspect``: the map box's height over width; ``pick``: what
// is picked; ``mine``: my turn (else just a map).
function mapScreen(hid, view, aspect, pick, mine, busy) {
  const t = S.turn || {}, hm = HERO_META[hid] || {}, h = (S.heroes || {})[hid] || {};
  const stepsLeft = (t.moveLeft || 0) + (t.freeSteps || 0);
  const dice = mine && stepsLeft > 0 ? `<span class="rdie sm">${stepsLeft}</span>` : "";
  const sub = !mine ? (S.phase === "heroes" && S.active && HERO_META[S.active] ? `${esc(HERO_META[S.active].label)}'s turn` : "Watching the dungeon")
    : t.allyRoll != null ? `Your companion: ${t.allyLeft || 0} square${t.allyLeft === 1 ? "" : "s"} left`
    : stepsLeft > 0 ? `<b>${stepsLeft}</b> square${stepsLeft === 1 ? "" : "s"} left`
    : `Move ${h.movement ?? 0} (${t.actionsLeft ?? 0}A left)`;
  return `<section class="screen map${mine ? " mine" : ""}">
    <header class="mhead"><button type="button" class="iconbtn" data-act="mapclose" aria-label="Back">${icon("back", 22)}</button>
      <span class="medal" style="--sz:46px;--c:${hm.color || "#8a6d1f"}" data-letter="${esc(hm.init || "?")}"><img src="${esc(heroArt(hid).src)}" alt="" draggable="false"></span>
      <div class="mt"><b>${mine ? "Move" : "Map"}</b><small>${sub}</small></div><span class="dice">${dice}</span></header>
    <div class="panel mapbox" id="mapbox">${mapSvg(view, aspect, pick, mine)}
      <div class="zoom"><button type="button" data-act="zoomin" aria-label="Zoom in">+</button><button type="button" data-act="zoomout" aria-label="Zoom out">\u2212</button>
        <button type="button" data-act="mapcenter" aria-label="Back to your hero">${icon("boot", 20)}</button></div></div>
    ${mine ? `<div class="legend"><span><i class="sw walk"></i>Walk there</span><span><i class="sw door"></i>Open the door</span>
      <span><i class="sw foe"></i>Attack</span><span><i class="sw trap"></i>Trap</span></div>${pickPanel(pick, busy)}` : ""}
    ${mine ? `<div class="row2"><button type="button" class="btn stone" data-act="mapclose">${icon("menu", 20)}Actions</button>
      <button type="button" class="btn blood" data-act="end" ${busy || t.leaveBlock ? "disabled" : ""}>${icon("hourglass", 20)}End turn</button></div>` : ""}
  </section>`;
}

export { inView, mapScreen, viewBox, viewOn, ZOOMS };
