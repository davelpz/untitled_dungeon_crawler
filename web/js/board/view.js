// board/view.js: Drawing: the dice tray, the 2D SVG board (cached static floor/walls + dynamic layers with
// delegated click handling) and the side panel (banner, actions, hero cards, log).
import { openAsk } from "./ask.js";
import { endQuest } from "./ending.js";
import { $, allyMeta, CS, esc, escortedBy, exploredSet, FURN_LABEL, fxChips, H, hasFx, HERO_META, hpOf, isVoid, isWallEdge, K, knownTraps, layoutSig, maxHpOf, MON_META, parseDoor, peek, reg, requestRender, rockSet, S, send, shownHero, shownLog, shownMonsters, T, theFig, theHero, TOPT, TRAP_NAME, ui, W } from "./core.js";
import { cap, figureStats, installPortraitFallback, monsterPhrase, monsterPortrait, numberMonsters, portraitSrc, reducedMotion } from "../shared.js";
import { KEYS, markKey } from "./keys.js";
import { aliveOrder, attack, endTurn, moveAlly, moveHero, openDoor, request, startMove, undoMove, useAbility } from "./turn.js";
import { openHero, openHeroId } from "./hero.js";
import { cardFace } from "./cards.js";
import { renderMonsters } from "./monsters.js";
import { cancelSpellTarget, confirmSpellTarget, openSpells, pickSpellTarget } from "./spells.js";
import { heroFxActive, lungeOf, pendingReady, showAttack } from "./fx.js";
import { actionIcon, renderZargonCard, statHtml, sweepBanner } from "./hud.js";
import { phoneBadge } from "./phones.js";
import { throwDice } from "./diceroll.js";

installPortraitFallback();

// ---------- SVG & Dice helpers ----------
const svgNS = "http://www.w3.org/2000/svg";
function el(tag, attrs, parent, text) {
  const e = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  if (parent) parent.appendChild(e);
  return e;
}
function shieldSvg(fill, stroke) {
  return `<svg viewBox="0 0 24 24"><path d="M12 2 4 5v6c0 5 3.4 9.3 8 11 4.6-1.7 8-6 8-11V5z" fill="${fill}" stroke="${stroke}" stroke-width="1.6"/></svg>`;
}
function faceHtml(f, hl) {
  const cls = "die" + (hl ? " hit" : "");
  if (f === "skull") return `<span class="${cls}" title="Skull">&#9760;</span>`;
  if (f === "white") return `<span class="${cls}" title="White shield">${shieldSvg("#fff", "#222")}</span>`;
  return `<span class="${cls}" title="Black shield">${shieldSvg("#1b1b1b", "#1b1b1b")}</span>`;
}
const FACES = ["skull", "skull", "skull", "white", "white", "black"];
function faceInner(f) { return f === "skull" ? "&#9760;" : f === "white" ? shieldSvg("#fff", "#222") : shieldSvg("#1b1b1b", "#1b1b1b"); }
const reduceMotion = reducedMotion;

let lastDiceSig;
const diceTimers = [];
function placeTray(box, hid) {
  if (!document.body.classList.contains("is3d")) { box.style.top = ""; return; }
  const card = hid && document.querySelector(`.hero[data-hero="${hid}"]`);
  if (!card) { box.style.top = ""; return; }
  const parent = box.offsetParent;
  const top = card.getBoundingClientRect().top - (parent ? parent.getBoundingClientRect().top : 0);
  box.style.top = Math.max(12, Math.round(top)) + "px";
}

function renderDice() {
  const d = S && S.dice, box = $("dice");
  if (d && d.fx && ui.heldDice) return;
  box.classList.toggle("empty", !d);
  box.classList.toggle("combat", !!(d && (d.combat || d.d20 != null)));
  if (!d) {
    box.innerHTML = `<span class="label">No roll yet</span><div class="faces"></div>`;
    lastDiceSig = null;
    return;
  }
  let faces = "";
  if (d.d20 != null) {
    const critCls = d.crit ? " crit" : d.hit ? " hit" : "";
    faces = `<span class="die d20${critCls}" title="Hit check: ${d.d20} + ${d.accuracy ?? 0} = ${d.hitTotal} vs Evasion ${d.evasion}">d20:${d.d20}</span>`;
    if (d.d6 && d.d6.length) faces += d.d6.map(n => `<span class="die red">${n}</span>`).join("");
  } else if (d.d6) {
    faces = d.d6.map(n => `<span class="die red">${n}</span>`).join("");
  } else if (d.red) {
    faces = d.red.map(n => `<span class="die red">${n}</span>`).join("");
  }
  if (d.combat) faces = d.combat.map(f => faceHtml(f, f === d.mark)).join("");
  if (d.vs && d.vs.length) faces += `<span style="align-self:center;color:var(--ink-dim)">vs</span>` + d.vs.map(f => faceHtml(f, f === d.vsMark)).join("");
  const summary = d.d20 != null
    ? ` (${d.d20}+${d.accuracy ?? 0}=${d.hitTotal} vs ${d.evasion}${d.crit ? " CRIT!" : d.hit ? ` → ${d.dmg} dmg` : " MISS"})`
    : "";
  box.innerHTML = `<span class="label">${esc(d.label + summary)}</span><div class="faces">${faces}</div>`;
  requestAnimationFrame(() => placeTray(box, d.hero));
  for (const id of diceTimers) { clearInterval(id); clearTimeout(id); }
  diceTimers.length = 0;
  const sig = JSON.stringify(d);
  if (lastDiceSig !== undefined && sig !== lastDiceSig && d.red && !d.d20 && !d.fx) throwDice(d.red);
  if (lastDiceSig !== undefined && sig !== lastDiceSig && !d.fx && !reducedMotion()) {
    box.querySelectorAll(".die").forEach((die, i) => {
      const fin = die.innerHTML, red = die.classList.contains("red"), isD20 = die.classList.contains("d20");
      die.classList.add("tumble");
      const iv = setInterval(() => {
        die.innerHTML = isD20 ? `d20:${1 + Math.floor(Math.random() * 20)}`
          : red ? String(1 + Math.floor(Math.random() * 6))
          : faceInner(FACES[Math.floor(Math.random() * 6)]);
      }, 70);
      const to = setTimeout(() => { clearInterval(iv); die.innerHTML = fin; die.classList.remove("tumble"); die.classList.add("landed"); }, T(420 + i * 90));
      diceTimers.push(iv, to);
    });
  }
  lastDiceSig = sig;
}

// ---------- 2D SVG Board (cached static floor & walls, dynamic layers) ----------
let boardLayers = null;
let staticFloorKey = null;
let staticLayoutKey = null;

function ensureBoardLayers(svg) {
  const lKey = layoutSig();
  if (!boardLayers || boardLayers.svg !== svg || !svg.contains(boardLayers.floor) || lKey !== staticLayoutKey) {
    svg.innerHTML = "";
    svg.setAttribute("viewBox", `0 0 ${W * CS} ${H * CS}`);
    const root = el("g", {}, svg);
    const floor = el("g", { "data-layer": "floor" }, root);
    const dynamic = el("g", { "data-layer": "dynamic" }, root);
    const walls = el("g", { "data-layer": "walls" }, root);
    const top = el("g", { "data-layer": "top" }, root);
    const wallPath = [];
    for (let y = 0; y < H; y++) for (let x = 0; x <= W; x++) if (isWallEdge("V", x, y)) wallPath.push(`M${x * CS} ${y * CS}V${(y + 1) * CS}`);
    for (let y = 0; y <= H; y++) for (let x = 0; x < W; x++) if (isWallEdge("H", x, y)) wallPath.push(`M${x * CS} ${y * CS}H${(x + 1) * CS}`);
    el("path", { d: wallPath.join(""), stroke: "#7e1d2a", "stroke-width": 5, "stroke-linecap": "square", fill: "none" }, walls);
    boardLayers = { svg, floor, dynamic, walls, top };
    staticLayoutKey = lKey;
    staticFloorKey = null;
  }
  const key = lKey + "|" + (peek() ? "P:" : "N:") + ((S.board && S.board.rock) || []).join(";");
  if (key !== staticFloorKey) {
    staticFloorKey = key;
    boardLayers.floor.innerHTML = "";
    const rock = rockSet(), showPeek = peek();
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      if (isVoid(x, y)) continue;
      let fill = reg(x, y) ? "#e8dbbd" : "#b3ac9f";
      if (showPeek && rock.has(K(x, y))) fill = "#6b5560";
      el("rect", { x: x * CS, y: y * CS, width: CS, height: CS, fill, stroke: "#00000022", "stroke-width": 1 }, boardLayers.floor);
    }
  }
  return boardLayers;
}

function drawBoardFeatures(g, to, escorted) {
  const stairs = S.board && S.board.stairs;
  if (stairs) {
    const sx = stairs.x * CS, sy = stairs.y * CS;
    el("rect", { x: sx + 2, y: sy + 2, width: CS * 2 - 4, height: CS * 2 - 4, fill: "#8a7f70", stroke: "#3a2f28", "stroke-width": 2 }, g);
    for (let i = 1; i < 6; i++) el("line", { x1: sx + 4, y1: sy + i * CS * 2 / 6, x2: sx + CS * 2 - 4, y2: sy + i * CS * 2 / 6, stroke: "#3a2f28", "stroke-width": 2 }, g);
  }
  if (escorted) {
    for (const k of to.ally.ends) {
      const [x, y] = k.split(",").map(Number);
      el("rect", { x: x * CS + 3, y: y * CS + 3, width: CS - 6, height: CS - 6, rx: 5, fill: "#d1a84c55", stroke: "#d1a84c", "stroke-width": 1.5, class: "cell-hot ally-reach", "data-bact": "ally", "data-k": k }, g);
    }
  } else if (to && to.move) {
    for (const k of to.move.ends) {
      const [x, y] = k.split(",").map(Number);
      el("rect", { x: x * CS + 3, y: y * CS + 3, width: CS - 6, height: CS - 6, rx: 5, fill: "#d1a84c55", stroke: "#d1a84c", "stroke-width": 1.5, class: "cell-hot", "data-bact": "move", "data-k": k }, g);
    }
  }
  for (const f of Object.values(S.furniture || {})) {
    const gg = el("g", {}, g);
    el("rect", { x: f.x * CS + 4, y: f.y * CS + 4, width: f.w * CS - 8, height: f.h * CS - 8, rx: 4, fill: f.t === "chest" ? "#8b5a2b" : "#6e5a4b", stroke: "#2b211b", "stroke-width": 2 }, gg);
    const lbl = FURN_LABEL[f.t] || f.t || "Furniture";
    const tall = f.h > f.w, room = (tall ? f.h : f.w) * CS - 10;
    const fs = Math.max(7, Math.min(12, room / (lbl.length * 0.56)));
    const tx = (f.x + f.w / 2) * CS, ty = (f.y + f.h / 2) * CS;
    el("text", { x: tx, y: ty + fs * 0.35, "text-anchor": "middle", "font-size": fs.toFixed(1), fill: "#f2ebdb", "font-weight": 700, transform: tall ? `rotate(-90 ${tx} ${ty})` : "" }, gg, lbl);
  }
  for (const b of Object.values(S.blocked || {})) {
    const gg = el("g", {}, g);
    el("rect", { x: b.x * CS + 1, y: b.y * CS + 1, width: CS - 2, height: CS - 2, fill: "#4a4040", stroke: "#1e1818", "stroke-width": 2 }, gg);
    el("path", { d: `M${b.x * CS + 6} ${b.y * CS + 6} L${b.x * CS + CS - 6} ${b.y * CS + CS - 6} M${b.x * CS + CS - 6} ${b.y * CS + 6} L${b.x * CS + 6} ${b.y * CS + CS - 6}`, stroke: "#9b8f8f", "stroke-width": 3 }, gg);
  }
  if (S.mine && S.mine.x != null) {
    const x = S.mine.x * CS, y = S.mine.y * CS;
    const gg = el("g", { "pointer-events": "none" }, g);
    el("rect", { x: x + 3, y: y + 3, width: CS - 6, height: CS - 6, rx: 2, fill: "#120c08", stroke: "#7a5230", "stroke-width": 4 }, gg);
    el("rect", { x: x + 9, y: y + 9, width: CS - 18, height: CS - 18, fill: "#000", opacity: .6 }, gg);
    for (const [cx, cy] of [[.3, .72], [.45, .78], [.6, .7], [.38, .62], [.53, .6]])
      el("circle", { cx: x + cx * CS, cy: y + cy * CS, r: CS * .08, fill: "#e8c25a", stroke: "#7a5a1a", "stroke-width": 1 }, gg);
    el("title", {}, gg, "The entrance to the mine");
  }
  for (const tr of (S.board && S.board.transitions) || []) {
    const x = tr.x * CS, y = tr.y * CS;
    const gg = el("g", { class: "zone-transition", "data-transition": tr.id, "pointer-events": "none" }, g);
    if (tr.kind === "portal") {
      el("circle", { cx: x + CS / 2, cy: y + CS / 2, r: CS * 0.38, fill: "#1c2b4a", stroke: "#69b7ff", "stroke-width": 2.5 }, gg);
      el("circle", { cx: x + CS / 2, cy: y + CS / 2, r: CS * 0.2, fill: "#69b7ff55", stroke: "#bde2ff", "stroke-width": 1.5 }, gg);
    } else {
      el("rect", { x: x + 3, y: y + 3, width: CS - 6, height: CS - 6, rx: 3, fill: "#5a4d3f", stroke: "#d9b45a", "stroke-width": 2 }, gg);
      for (let i = 1; i <= 3; i++)
        el("line", { x1: x + 6, y1: y + i * CS / 4, x2: x + CS - 6, y2: y + i * CS / 4, stroke: "#2a2018", "stroke-width": 2 }, gg);
    }
    el("title", {}, gg, tr.label || tr.toZone);
  }
}

function drawBoardTraps(g, to) {
  for (const t of knownTraps()) {
    const x = t.x * CS, y = t.y * CS;
    const gg = el("g", { "pointer-events": "none" }, g);
    if (t.kind === "chest") {
      el("circle", { cx: x + CS - 9, cy: y + 9, r: 8, fill: "#c2410c", stroke: "#2b1a0e", "stroke-width": 1.5 }, gg);
      el("text", { x: x + CS - 9, y: y + 13, "text-anchor": "middle", "font-size": 12, "font-weight": 800, fill: "#fff" }, gg, "!");
    } else if (t.kind === "pit" && t.sprung) {
      el("rect", { x: x + 3, y: y + 3, width: CS - 6, height: CS - 6, rx: 4, fill: "#1c1512", stroke: "#5b3a26", "stroke-width": 3 }, gg);
      el("rect", { x: x + 9, y: y + 9, width: CS - 18, height: CS - 18, rx: 3, fill: "#000", opacity: .55 }, gg);
    } else if (t.kind === "block" && t.sprung) {
      el("rect", { x: x + 1, y: y + 1, width: CS - 2, height: CS - 2, fill: "#6b625a", stroke: "#2a2420", "stroke-width": 2 }, gg);
      for (const [cx, cy, r] of [[.3, .32, .17], [.68, .3, .14], [.45, .66, .2], [.75, .72, .12]])
        el("circle", { cx: x + cx * CS, cy: y + cy * CS, r: r * CS, fill: "#8d8378", stroke: "#3a322c", "stroke-width": 1.5 }, gg);
    } else {
      el("rect", { x: x + 4, y: y + 4, width: CS - 8, height: CS - 8, rx: 4, fill: "#c2410c22", stroke: "#c2410c", "stroke-width": 2, "stroke-dasharray": "5 3" }, gg);
      el("text", { x: x + CS / 2, y: y + CS / 2 + 5, "text-anchor": "middle", "font-size": 14, "font-weight": 800, fill: "#c2410c" }, gg,
        t.kind === "pit" ? "PIT" : t.kind === "spear" ? "\u2191" : "\u25bc");
    }
    el("title", {}, gg, (t.sprung ? "Sprung " : "Found: ") + TRAP_NAME[t.kind]);
  }
  for (const k of S.looseCeiling || []) {
    const [lx, ly] = k.split(",").map(Number), x = lx * CS, y = ly * CS;
    const gg = el("g", { "pointer-events": "none" }, g);
    el("path", { d: `M${x + CS * .18} ${y + CS * .22} L${x + CS * .42} ${y + CS * .45} L${x + CS * .36} ${y + CS * .7} M${x + CS * .42} ${y + CS * .45} L${x + CS * .78} ${y + CS * .38}`,
      stroke: "#3a322c", "stroke-width": 1.6, fill: "none", opacity: .8 }, gg);
    for (const [cx, cy, r] of [[.66, .68, .07], [.28, .78, .05], [.74, .22, .05], [.52, .58, .04]])
      el("circle", { cx: x + cx * CS, cy: y + cy * CS, r: r * CS, fill: "#8d8378", stroke: "#3a322c", "stroke-width": 1 }, gg);
    el("title", {}, gg, "Loose ceiling: roll 1d6 on stepping here (4 to 6 costs 1 HP)");
  }
  for (const j of (to && to.jumps) || []) {
    const [lx, ly] = j.to;
    const r = el("rect", { x: lx * CS + 5, y: ly * CS + 5, width: CS - 10, height: CS - 10, rx: 5, fill: "#4f7fd955", stroke: "#4f7fd9", "stroke-width": 2, "stroke-dasharray": "4 3", class: "cell-hot", "data-bact": "jump", "data-trap": j.trap.join(","), "data-to": j.to.join(",") }, g);
    el("title", {}, r, `Jump the ${TRAP_NAME[(S.traps[K(j.trap[0], j.trap[1])] || {}).kind] || "trap"} to here (2 moves, fails on a 1 on 1d6)`);
  }
}

function drawBoardFogAndDoors(g, to) {
  const known = exploredSet();
  if (known) {
    const fog = [];
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (!known.has(K(x, y))) {
      const x0 = x * CS - (x === 0 ? 4 : 1), y0 = y * CS - (y === 0 ? 4 : 1);
      const x1 = (x + 1) * CS + (x === W - 1 ? 4 : 1), y1 = (y + 1) * CS + (y === H - 1 ? 4 : 1);
      fog.push(`M${x0} ${y0}H${x1}V${y1}H${x0}z`);
    }
    if (fog.length) el("path", { d: fog.join(""), fill: "#15110f", class: "fog", "pointer-events": "none" }, g);
  }
  const secretFound = new Set(S.secretFound || []);
  for (const d of Object.keys(S.doors || {}).map(parseDoor)) {
    const st = S.doors[d.key];
    const vert = d.d === "V";
    const cx = vert ? d.x * CS : (d.x + .5) * CS, cy = vert ? (d.y + .5) * CS : d.y * CS;
    const w = vert ? 12 : 26, hgt = vert ? 26 : 12;
    const gg = el("g", { opacity: st ? 1 : .35 }, g);
    if (st === "open") {
      el("rect", { x: cx - w / 2, y: cy - hgt / 2, width: w, height: hgt, fill: "#e8dbbd", stroke: "none" }, gg);
      el("rect", { x: cx - w / 2, y: cy - hgt / 2, width: w, height: hgt, fill: "none", stroke: "#8b5a2b", "stroke-width": 2, "stroke-dasharray": "3 3" }, gg);
      if (secretFound.has(d.key)) el("title", {}, gg, "A secret door, found and open");
    } else {
      const canOpen = !!to && st === "closed" && (to.doors || []).includes(d.key);
      const attrs = { x: cx - w / 2, y: cy - hgt / 2, width: w, height: hgt, rx: 2, fill: canOpen ? "#d1a84c" : secretFound.has(d.key) ? "#8d867e" : "#8b5a2b", stroke: "#2b1a0e", "stroke-width": 2, class: canOpen ? "cell-hot" : "" };
      if (canOpen) { attrs["data-bact"] = "door"; attrs["data-key"] = d.key; }
      const r = el("rect", attrs, gg);
      if (canOpen) el("title", {}, r, "Open this door (free)");
    }
  }
}

function drawBoardFigures(g, to, escorted) {
  for (const id of S.order) {
    const hh = shownHero(id); if (!hh || hh.alive || hh.escaped) continue;
    const cx = (hh.x + .5) * CS, cy = (hh.y + .5) * CS;
    const f = heroFxActive(id, "fall");
    const gg = el("g", { "pointer-events": "none" }, g);
    if (f) el("circle", { cx, cy, r: 15, class: "fx-ring red", style: `animation-delay:-${f}ms` }, gg);
    el("ellipse", { cx, cy: cy + 5, rx: 17, ry: 7, fill: "rgba(40,20,20,.28)" }, gg);
    const tok = el("g", { class: "htok " + (f ? "falling" : "lying"), style: f ? `animation-delay:-${f}ms` : "" }, gg);
    el("circle", { cx, cy, r: 15, fill: HERO_META[id].color, stroke: "#4a4252", "stroke-width": 2.5, opacity: .72 }, tok);
    el("text", { x: cx, y: cy + 6, "text-anchor": "middle", "font-size": 17, "font-weight": 800, fill: "#fff", opacity: .9 }, tok, HERO_META[id].init);
    el("circle", { cx: cx + 12, cy: cy - 10, r: 8, fill: "#2a0f12", stroke: "#e0483f", "stroke-width": 1.5 }, gg);
    el("text", { x: cx + 12, y: cy - 6, "text-anchor": "middle", "font-size": 11, fill: "#f2ebdb" }, gg, "\u2620");
    el("title", {}, gg, `${HERO_META[id].label} has fallen here`);
  }
  const mons = Object.values(shownMonsters());
  const dupNums = numberMonsters(mons);
  const near = new Set((to && to.near) || []);
  const canStrike = S.turn && ((S.turn.actionsLeft ?? 0) > 0 || (S.turn.freeAttacks ?? 0) > 0);
  const spellAim = !!(ui.spellTarget && ui.spellTarget.targetKind === "monster");
  for (const m of mons) {
    const adj = near.has(m.id);
    const gg = el("g", { class: "cell-hot", "data-bact": "monster", "data-mid": m.id }, g);
    const lu = lungeOf("m:" + m.id);
    if (lu) { gg.classList.add("lunge"); gg.setAttribute("style", `--lx:${lu.dx}px;--ly:${lu.dy}px;animation-delay:-${lu.ms}ms`); }
    const cx = (m.x + .5) * CS, cy = (m.y + .5) * CS;
    const spellPicked = spellAim && ui.spellTarget.target === m.id;
    el("circle", { cx, cy, r: 16, fill: m.name ? "#1f4d2c" : "#2f6a3c", stroke: spellPicked ? "#e7c573" : (spellAim ? "#5ce1e6" : (ui.selected === m.id ? "#d1a84c" : (adj && canStrike ? "#e0483f" : "#0f2416"))), "stroke-width": spellPicked ? 5 : (spellAim || ui.selected === m.id || (adj && canStrike) ? 4 : 2.5) }, gg);
    el("text", { x: cx, y: cy + 5, "text-anchor": "middle", "font-size": 13, "font-weight": 700, fill: "#f2ebdb" }, gg, MON_META[m.t][1]);
    const st = figureStats(m);
    if (st.maxHp > 1) {
      const bw = 26, bh = 4, pct = Math.max(0, Math.min(1, st.hp / st.maxHp));
      el("rect", { x: cx - bw / 2, y: cy + 12, width: bw, height: bh, rx: 1, fill: "#2a2020" }, gg);
      el("rect", { x: cx - bw / 2, y: cy + 12, width: Math.round(bw * pct), height: bh, rx: 1, fill: "#6fae6a" }, gg);
    }
    if (m.name) el("text", { x: cx, y: cy - 19, "text-anchor": "middle", "font-size": 11, "font-weight": 700, fill: "#1f4d2c" }, gg, m.name);
    const dNum = dupNums.get(m.id);
    if (dNum) {
      el("circle", { cx: cx - 13, cy: cy - 13, r: 8, fill: "#141118", stroke: "#f2e8d4", "stroke-width": 1.5 }, gg);
      el("text", { x: cx - 13, y: cy - 9.5, "text-anchor": "middle", "font-size": 10, "font-weight": 800, fill: "#fff" }, gg, String(dNum));
    }
    const asleep = hasFx(m, "sleep"), staggered = (m.actionsPenalty || 0) > 0, chilled = (m.movePenalty || 0) > 0;
    if (asleep || staggered) el("text", { x: cx + 14, y: cy - 10, "text-anchor": "middle", "font-size": 12, "font-weight": 800, fill: "#86a3e0" }, gg, asleep ? "Zz" : "!");
    const mTitle = m.name || (dNum ? `${MON_META[m.t][0]} ${dNum}` : MON_META[m.t][0]);
    el("title", {}, gg, `${mTitle}  HP ${st.hp}/${st.maxHp} · Move ${st.movement} · Acc +${st.accuracy} · Power ${st.power}d6 · Eva ${st.evasion} · Arm ${st.armor}${asleep ? " · ASLEEP" : ""}${staggered ? " · STAGGERED (-1 Action)" : ""}${chilled ? ` · CHILLED (-${m.movePenalty} Move)` : ""}`);
  }
  for (const a of Object.values(S.allies || {})) {
    const am = allyMeta(a), cx = (a.x + .5) * CS, cy = (a.y + .5) * CS;
    const gg = el("g", { class: "ally", "data-ally": a.id }, g);
    const lu = lungeOf("a:" + a.id);
    if (lu) { gg.classList.add("lunge"); gg.setAttribute("style", `--lx:${lu.dx}px;--ly:${lu.dy}px;animation-delay:-${lu.ms}ms`); }
    if (a.alive === false) {
      el("ellipse", { cx, cy: cy + 5, rx: 17, ry: 7, fill: "rgba(40,20,20,.28)" }, gg);
      el("circle", { cx, cy, r: 15, fill: am.color, stroke: "#4a4252", "stroke-width": 2.5, opacity: .6 }, gg);
      el("text", { x: cx + 12, y: cy - 6, "text-anchor": "middle", "font-size": 11, fill: "#f2ebdb" }, gg, "\u2620");
      el("title", {}, gg, `${am.label} has fallen here`);
      continue;
    }
    if (escorted && escorted.id === a.id) el("circle", { cx, cy, r: 19, fill: "none", stroke: "#d1a84c", "stroke-width": 3 }, gg);
    el("rect", { x: cx - 15, y: cy - 15, width: 30, height: 30, rx: 7, fill: am.color, stroke: "#f2ebdb", "stroke-width": 2 }, gg);
    el("text", { x: cx, y: cy + 6, "text-anchor": "middle", "font-size": 17, "font-weight": 800, fill: "#fff" }, gg, am.init);
    const st = figureStats(a);
    const pipN = Math.min(st.maxHp, 8), filled = st.maxHp > 0 ? Math.ceil((st.hp / st.maxHp) * pipN) : 0;
    for (let i = 0; i < pipN; i++)
      el("rect", { x: cx - (pipN * 5) / 2 + i * 5, y: cy + 12, width: 4, height: 4, fill: i < filled ? "#6fae6a" : "#4b3f3f" }, gg);
    const esc_ = a.escort && HERO_META[a.escort] ? ` · moved by ${theHero(a.escort)}` : "";
    el("title", {}, gg, `${am.label}  HP ${st.hp}/${st.maxHp} · Eva ${st.evasion} · Arm ${st.armor} · cannot attack${esc_}${a.safe ? " · on the stairway" : ""}`);
  }
  const placed = {};
  const heroSpellAim = !!(ui.spellTarget && ui.spellTarget.targetKind === "hero");
  for (const id of S.order) {
    const hh = shownHero(id); if (!hh.alive) continue;
    const k = K(hh.x, hh.y); const n = placed[k] = (placed[k] || 0) + 1;
    const off = n > 1 ? [[0, 0], [8, -8], [-8, 8], [8, 8]][n - 1] : [0, 0];
    const cx = (hh.x + .5) * CS + off[0], cy = (hh.y + .5) * CS + off[1];
    const active = S.active === id;
    const hPicked = heroSpellAim && ui.spellTarget.target === id;
    const lu = lungeOf("h:" + id);
    const hAttrs = {};
    if (heroSpellAim) { hAttrs.class = lu ? "cell-hot lunge" : "cell-hot"; hAttrs["data-bact"] = "hero"; hAttrs["data-hid"] = id; }
    else if (lu) hAttrs.class = "lunge";
    if (lu) hAttrs.style = `--lx:${lu.dx}px;--ly:${lu.dy}px;animation-delay:-${lu.ms}ms`;
    const hg = el("g", hAttrs, g);
    if (hPicked) el("circle", { cx, cy, r: 20, fill: "none", stroke: "#e7c573", "stroke-width": 4.5 }, hg);
    else if (heroSpellAim) el("circle", { cx, cy, r: 20, fill: "none", stroke: "#5ce1e6", "stroke-width": 3.5 }, hg);
    else if (active) el("circle", { cx, cy, r: 19, fill: "none", stroke: "#d1a84c", "stroke-width": 3 }, hg);
    const r = heroFxActive(id, "rise");
    if (r) el("circle", { cx, cy, r: 15, class: "fx-ring green", style: `animation-delay:-${r}ms` }, hg);
    const tok = el("g", { class: "htok" + (r ? " rising" : ""), style: r ? `animation-delay:-${r}ms` : "" }, hg);
    el("circle", { cx, cy, r: 15, fill: hasFx(hh, "stone") ? "#8d8b86" : HERO_META[id].color, stroke: "#f2ebdb", "stroke-width": 2 }, tok);
    el("text", { x: cx, y: cy + 6, "text-anchor": "middle", "font-size": 17, "font-weight": 800, fill: "#fff" }, tok, HERO_META[id].init);
  }
}

function renderBoard() {
  const { dynamic, top } = ensureBoardLayers($("board"));
  dynamic.innerHTML = "";
  top.innerHTML = "";
  const myTurn = S && S.phase === "heroes" && S.turn && !ui.busy;
  const to = myTurn ? TOPT() : null;
  const escorted = to && to.ally ? (S.allies || {})[to.ally.id] : null;
  drawBoardFeatures(dynamic, to, escorted);
  drawBoardTraps(dynamic, to);
  drawBoardFogAndDoors(top, to);
  drawBoardFigures(top, to, escorted);
}

// ---------- Side panel ----------
function renderBanner(end) {
  const b = $("banner");
  if (S.questOver && S.phase !== "armory") {
    const won = S.questOver.outcome === "won";
    b.className = won ? "banner" : "banner zargon";
    b.innerHTML = `<div class="eyebrow">${won ? "The quest is won" : "The quest is lost"}</div><div class="who">${won ? "Quest complete!" : "All is lost"}</div><div class="what">${esc(cap(S.questOver.why).replace(/\.$/, ""))}. ${end && end.soon ? "Malakor closes the book on this quest…" : "End the quest when you are ready."}</div>`;
  } else if (S.phase === "heroes") {
    const hm = HERO_META[S.active];
    b.className = "banner";
    const esc_ = S.turn.allyRoll != null ? escortedBy(S.active) : null;
    const al = S.turn.actionsLeft ?? 2;
    const pips = "●".repeat(Math.max(0, al)) + "○".repeat(Math.max(0, 2 - al));
    const extras = [];
    if ((S.turn.freeAttacks || 0) > 0) extras.push(`+${S.turn.freeAttacks} Free Attack`);
    if ((S.turn.freeSteps || 0) > 0) extras.push(`+${S.turn.freeSteps} Free Step${S.turn.freeSteps === 1 ? "" : "s"}`);
    const what = esc_ ? (S.turn.allyLeft > 0 ? `Move ${allyMeta(esc_).label}: ${S.turn.allyLeft} square${S.turn.allyLeft === 1 ? "" : "s"} left. Click a gold square.` : `${allyMeta(esc_).label} has moved. End the turn.`) :
      (S.turn.freeSteps || 0) > 0 ? `Nimble Step: ${S.turn.freeSteps} free square${S.turn.freeSteps === 1 ? "" : "s"} left. Click a gold square.` :
      S.turn.moveLeft > 0 ? `Moving: ${S.turn.moveLeft} square${S.turn.moveLeft === 1 ? "" : "s"} left · Click a gold square (opening a door is free).` :
      al > 0 ? `Actions ${pips} (${al} left)${extras.length ? " · " + extras.join(" · ") : ""}. Choose Move or another action.` :
      extras.length ? `${extras.join(" · ")} remaining, or end the turn.` : "No Actions left. End the turn when ready.";
    const fresh = (S.round || 1) > 1 && S.active === aliveOrder()[0] && al === 2 && !S.turn.moved;
    b.innerHTML = `${fresh ? `<div class="eyebrow">GM turn complete · Round ${S.round}</div>` : ""}<div class="who" style="color:${hm.color}">${esc(hm.label)}'s turn <span class="apips" title="${al} of 2 Actions remaining">${pips}</span></div><div class="what">${esc(what)}</div>`;
  } else if (S.phase === "zargon") {
    b.className = "banner zargon";
    const n = (S.pending || []).length;
    b.innerHTML = S.zargonDone
      ? `<div class="eyebrow">Monsters have moved</div><div class="who">Malakor's turn: defend!</div><div class="what">Roll defense for the ${n === 1 ? "attack" : n + " attacks"} below. Malakor's turn ends after the last defense.</div>`
      : S.options && S.options.zargonPlays
      ? `<div class="eyebrow">His monsters stir</div><div class="who">Malakor's turn</div><div class="what">Malakor is moving his monsters.</div>`
      : `<div class="eyebrow">Waiting for Claude</div><div class="who">Malakor's turn</div><div class="what">Malakor's turn. Type go in Claude. The board updates when the monsters move.</div>`;
  } else if (S.phase === "armory") {
    b.className = "banner";
    b.innerHTML = `<div class="eyebrow">Between quests</div><div class="who">The armory is open</div><div class="what">Spend your gold in the armory, then start the next quest from the quest book (both in the Menu).</div>`;
  } else {
    b.className = "banner zargon";
    b.innerHTML = `<div class="who">Quest over</div><div class="what">Type go in Claude to end the quest, or restart it from the Menu.</div>`;
  }
  sweepBanner();
}

const REQ_LABEL = { treasure: "searches for treasure", secret: "searches for secret doors", traps: "searches for traps", spell: "wants to cast a spell", other: "asks Malakor something", ruling: "waits for Malakor's ruling on a search" };

function renderPendingAndRequests() {
  const pend = S.pending || [];
  $("pending").innerHTML = pend.slice(0, 1).map(p => {
    const m = (S.monsters || {})[p.mid]; const mn = m ? (m.name || MON_META[m.t][0]) : (p.mname || "A monster");
    const hm = { label: theFig(p.hero).replace(/^the /, "") }, ready = pendingReady(p.id), who = theFig(p.hero);
    const more = pend.length > 1 ? `<div class="t" style="opacity:.7;font-size:12px">${pend.length - 1} more attack${pend.length === 2 ? "" : "s"} to come</div>` : "";
    return ready ? `<div class="pending"><div class="t">${esc(mn)} attacks ${esc(who)}: ${p.hits} skull${p.hits === 1 ? "" : "s"}.</div>
      <div class="pnote">${esc(hm.label)} rolls Defend on the battle panel. <a href="#" data-show="${esc(p.id)}">Show attack</a></div>${more}</div>`
      : `<div class="pending"><div class="t">${esc(mn)} is attacking ${esc(who)}…</div>${more}</div>`;
  }).join("");
  const reqs = S.requests || [];
  $("requests").innerHTML = reqs.length ? `<div class="requests">
      <div class="eyebrow">Waiting for Malakor</div>
      ${reqs.map(r => `<div class="t">${esc((HERO_META[r.hero] || { label: r.hero }).label)} ${r.text ? `asks: ${esc(r.text)}` : `${esc(REQ_LABEL[r.kind] || r.kind)}.`}</div>`).join("")}
      <div class="pnote">${S.options && S.options.zargonAnswers && reqs.every(r => r.text && !r.unanswered) ? "Malakor considers his answer…" : "Type go in Claude."}</div></div>` : "";
}

function renderSpellTargetCard(a, monsNow) {
  const st = ui.spellTarget;
  const isHeroTgt = st.targetKind === "hero";
  const tm = st.target ? (isHeroTgt ? shownHero(st.target) : monsNow[st.target]) : null;
  const card = document.createElement("div");
  card.className = "spell-card" + (tm ? " ready" : "");
  let tgtArt = "", headline = "", subline = "";
  if (tm) {
    const f = figureStats(tm);
    if (isHeroTgt) {
      const phrase = st.target === st.caster ? "yourself" : theHero(st.target);
      headline = `${st.spell} on ${phrase}?`;
      const pSrc = ui.portraits[st.target] || portraitSrc(st.target);
      tgtArt = `<div class="sc-tgt-pt"><img alt="" src="${esc(pSrc)}"></div>`;
    } else {
      const dupNums = numberMonsters(monsNow);
      const phrase = monsterPhrase(tm, MON_META[tm.t][0], dupNums.get(tm.id) || 0);
      headline = `${st.spell} on ${phrase}?`;
      const pt = monsterPortrait(tm);
      tgtArt = `<div class="sc-tgt-pt"><img alt="" src="${esc(pt.src)}" data-fb="${esc(pt.fb)}"></div>`;
    }
    subline = `${f.hp} of ${f.maxHp} HP left &middot; Eva ${f.evasion} &middot; Arm ${f.armor}`;
  } else {
    headline = `${st.spell}`;
    subline = isHeroTgt
      ? "Click a hero on the board or portrait rail to choose a target."
      : "Click a monster on the board to choose a target.";
  }
  card.innerHTML = `
    <div class="sc-art">
      <div class="sc-spell-thumb">${cardFace(st.spell, "spells")}</div>
      ${tgtArt}
    </div>
    <div class="sc-info">
      <div class="sc-title">${esc(headline)}</div>
      <div class="sc-sub">${subline}</div>
      ${st.msg ? `<div class="sc-err" role="alert">${esc(st.msg)}</div>` : ""}
    </div>
    <div class="sc-btns"></div>`;
  const btns = card.querySelector(".sc-btns");
  const addBtn = (label, fn, cls) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = label; b.className = cls; b.disabled = ui.busy;
    b.addEventListener("click", fn); btns.appendChild(b);
  };
  addBtn("Cancel", cancelSpellTarget, "sc-cancel");
  if (tm) addBtn("Cast it", confirmSpellTarget, "sc-confirm");
  else addBtn("Change spell", () => { cancelSpellTarget(); openSpells(); }, "sc-change");
  a.appendChild(card);
}

function renderActionBar(end, pend) {
  const is3d = document.body.classList.contains("is3d"), live = $("actions");
  const freeze = is3d && ui.busy && live.children.length;
  if (freeze) live.querySelectorAll("button").forEach(x => { x.disabled = true; });
  const a = freeze ? document.createElement("div") : live;
  if (!freeze) a.innerHTML = "";
  let hint = "";
  const btn = (label, fn, dis, cls, key) => {
    const x = document.createElement("button"); x.type = "button";
    x.innerHTML = actionIcon(label) + `<span>${esc(label)}</span>`; x.title = label;
    x.disabled = !!dis; if (cls) x.className = cls;
    if (dis && !ui.busy && !/^(Rolled |Moving )/.test(label)) x.classList.add("na");
    if (key) markKey(x, key);
    x.addEventListener("click", fn); a.appendChild(x); return x;
  };
  if (end && !end.soon && !pend.length) btn("End the quest", endQuest, ui.busy, "wide primary");
  if (S.phase === "heroes" && !pend.length) {
    const t = S.turn, hh = S.heroes[S.active], to = TOPT() || {};
    const monsNow = shownMonsters();
    const near = (to.near || []).map(id => monsNow[id]).filter(Boolean);
    let sel = ui.selected && monsNow[ui.selected];
    if ((!sel || !near.includes(sel)) && near.length === 1) sel = near[0];
    const adj = sel && near.includes(sel);
    if (ui.spellTarget && ui.spellTarget.caster !== S.active) ui.spellTarget = null;
    if (ui.spellTarget && ui.spellTarget.target) {
      const ok = ui.spellTarget.targetKind === "hero"
        ? !!(shownHero(ui.spellTarget.target) && shownHero(ui.spellTarget.target).alive)
        : !!monsNow[ui.spellTarget.target];
      if (!ok) ui.spellTarget.target = null;
    }
    if (ui.spellTarget) {
      renderSpellTargetCard(a, monsNow);
      $("hint").textContent = "";
      return;
    }
    const ally = escortedBy(S.active);
    if (ally && t.allyRoll != null) {
      btn(`Moving ${allyMeta(ally).label} (${t.allyLeft} sq left)`, () => {}, true, "brass");
      btn("End turn", endTurn, ui.busy || !!t.allyLeaveBlock, "wide primary", "end");
      $("hint").textContent = t.allyLeaveBlock ? `The ceiling is coming down! Click a square next to ${allyMeta(ally).label} to move him clear.`
        : t.allyLeft > 0 ? `Click a gold square to move ${allyMeta(ally).label}. He can pass heroes but not stop on one.` : "";
      return;
    }
    const al = t.actionsLeft ?? 2, fa = t.freeAttacks || 0, canAct = al > 0;
    const mv = hh.movement ?? 6;
    btn(t.moveLeft > 0 ? `Moving (${t.moveLeft} sq left)` : `Move (${mv} sq)`, startMove, t.moveLeft > 0 || !canAct || ui.busy, "brass", "roll");
    const canCancelMove = !t.moved && !!t.moveActionSpent && (t.moveLeft || 0) > 0;
    btn(canCancelMove ? "Cancel move" : "Take back move", undoMove, (!t.moved && !canCancelMove) || t.noUndo || ui.busy, "", "undo");
    const target = (ui.selected && monsNow[ui.selected]) || sel;
    const rawOpts = target ? ((to.attacks || {})[target.id] || []) : [];
    const opts = target ? attackLabels(hh, target, rawOpts) : [];
    const hasMeleeTarget = rawOpts.some(o => o.how === "melee" || o.how === "fists");
    if (!opts.length) btn(adj ? `Attack ${sel.name || MON_META[sel.t][0]}` : "Attack", () => attack(sel.id), true, "primary");
    opts.forEach((o, i) => btn(o.label, () => send("attack", { hero: S.active, monster: target.id, weapon: o.weapon }),
      (!canAct && fa <= 0) || ui.busy, i === 0 ? "primary" : "", i === 0 ? "attack" : ""));
    for (const ab of to.abilities || []) {
      const cd = ab.cooldownLeft || 0;
      const needsMonster = ab.target === "monster";
      const targetOk = !needsMonster || (ab.meleeOnly ? hasMeleeTarget : opts.length > 0);
      const abLabel = cd > 0 ? `${ab.name} (CD ${cd}T)` : ab.name;
      const abDis = ui.busy || !canAct || cd > 0 || !targetOk;
      const bEl = btn(abLabel, () => useAbility(ab.name, needsMonster ? target.id : null), abDis, "brass");
      bEl.title = `${ab.name} (Cooldown ${ab.cooldown}T): ${ab.text}`;
    }
    btn("Cast spell", () => openSpells(), !canAct || ui.busy || !to.canCast, "", "cast");
    const why = to.searchWhy || {};
    const search = (label, kind, key) => {
      const x = btn(label, () => request(kind), !canAct || ui.busy || !!why[kind], "", key);
      if (why[kind]) x.title = `${label}: ${why[kind]} (${KEYS[key].show})`;
    };
    search("Search treasure", "treasure", "treasure");
    search("Search traps & doors", "traps_and_secrets", "traps");
    btn("Ask Malakor", openAsk, ui.busy, "", "ask");
    for (const vid of to.freeVines || [])
      btn(vid === S.active ? "Break free of the vines" : `Free ${theHero(vid)}`, () => send("free_hero", { hero: S.active, target: vid }), !canAct || ui.busy, "wide");
    for (const fid of to.pickUp || [])
      btn("Pick up the chest", () => send("pick_up", { hero: S.active, furniture: fid }), ui.busy, "wide");
    if (to.throughDoor) btn("Through the door", () => send("through_door", { hero: S.active }), ui.busy, "wide brass");
    for (const tr of to.transitions || [])
      btn(tr.label || `Go to ${tr.toZone}`, () => send("change_zone", { hero: S.active, transition: tr.id }), ui.busy, "wide brass");
    if (to.takeGold) btn("Take the gold", () => send("take_gold", { hero: S.active }), ui.busy, "wide");
    if (to.dropGold) btn("Put down the gold", () => send("drop_gold", { hero: S.active }), ui.busy, "wide");
    for (const tr of to.disarm || [])
      btn(`Disarm the ${TRAP_NAME[tr.kind]}`, () => send("disarm", { hero: S.active, trap: [tr.x, tr.y] }), ui.busy, "wide");
    if (ally) btn(`Move ${allyMeta(ally).label} (${ally.movement ?? 4} sq)`, () => send("ally_roll", { hero: S.active, ally: ally.id }), ui.busy || !!t.leaveBlock, "wide brass");
    btn("End turn", endTurn, ui.busy || !!t.leaveBlock, "wide primary", "end");
    if (ally && !hint) hint = `You escort ${allyMeta(ally).label}: take your own turn first, then move him (${ally.movement ?? 4} sq; ends your own moves and actions).`;
    if (t.leaveBlock) hint = "The ceiling is coming down! Click a square next to you to scramble clear: that ends your turn.";
    else if ((to.jumps || []).length && !hint) hint = "Blue squares: jump the trap (2 moves, fails on a 1 on 1d6).";
    if (hint) { /* trap hint wins */ }
    else if (near.length > 1 && !adj && (canAct || fa > 0)) hint = "Several monsters are in reach (red rings). Click the one to attack.";
    else if (ui.selected && monsNow[ui.selected] && !opts.length) hint = "Move next to a monster to attack it.";
    else if (!target && Object.values(to.attacks || {}).some(l => l.some(o => o.how === "shoot" || o.how === "throw"))) hint = "Click a monster to shoot or throw at it.";
  }
  $("hint").textContent = hint;
}

function renderSide() {
  const zSuffix = S && S.board && S.board.zoneName ? ` - ${S.board.zoneName}` : "";
  $("qname").textContent = S && S.board ? `Quest ${S.board.quest}: ${S.board.name}${zSuffix}` : "Blade & Sorcery";
  $("round").textContent = S ? `Round ${S.round || 1}` : "";
  const end = S.options && S.options.ending;
  renderBanner(end);
  renderPendingAndRequests();
  renderActionBar(end, S.pending || []);
  renderHeroCards();
}

function renderHeroCards() {
  const heroAim = !!(ui.spellTarget && ui.spellTarget.targetKind === "hero");
  $("heroes").innerHTML = S.order.map(id => {
    const h = shownHero(id), hm = HERO_META[id];
    const { hp, maxHp, accuracy: acc, power: pwr, evasion: eva, armor: arm, movement: mv } = figureStats(h);
    const hurt = h.alive && hp <= Math.max(1, Math.floor(maxHp / 3));
    const pt = ui.portraits[id] ? `<img alt="" src="${ui.portraits[id]}">` : `<span class="init">${esc(hm.init)}</span>`;
    const spellCls = heroAim && h.alive ? (ui.spellTarget.target === id ? " spell-picked" : " spell-aim") : "";
    return `<button type="button" class="hero${S.active === id && S.phase === "heroes" ? " active" : ""}${h.alive ? "" : h.escaped ? " escaped" : " dead"}${hurt ? " hurt" : ""}${spellCls}" data-hero="${id}" aria-label="${esc(hm.label)} details" style="--hc:${hm.color}">
      <div class="pt">${pt}</div>
      <div class="stats">${statHtml("body", hp, `HP ${hp}/${maxHp}`)}${statHtml("atk", `${pwr}d6`, `Power ${pwr}d6 · Accuracy +${acc}`)}${statHtml("def", eva, `Evasion ${eva} · Armor ${arm}`)}${statHtml("mind", arm, `Armor ${arm} · Move ${mv}`)}</div>
      <div class="nm">${esc(hm.label)}${phoneBadge(id)}</div>
      <div class="top">
        <span class="name"><span class="dot" style="background:${hm.color}"></span>${esc(hm.label)}${h.name ? ` <small class="htype">${esc(hm.type)}</small>` : ""}${h.alive || h.escaped ? "" : " ✝"}${phoneBadge(id)}</span>
        <span class="gauges">
          <span class="gauge" title="HP ${hp}/${maxHp}">${pie(hp, maxHp, "#6fae6a")}${hp}</span>
          <span class="gauge" title="Move ${mv}">${mv}m</span>
        </span>
      </div>
      <div class="bottom">
        <span><span class="lbl">Acc</span> <strong>+${acc}</strong><span class="sep">·</span><span class="lbl">Pwr</span> <strong>${pwr}d6</strong><span class="sep">·</span><span class="lbl">Eva</span> <strong>${eva}</strong><span class="sep">·</span><span class="lbl">Arm</span> <strong>${arm}</strong></span>
        <span class="more">Details ›</span>
      </div>
      ${allyCard(id)}
      ${escortedBy(id) ? (a => `<div class="fxchips"><span class="fxchip ally-chip" title="Moves ${esc(allyMeta(a).label)} after their own turn">Escorting ${esc(allyMeta(a).label)} · HP ${hpOf(a)}/${maxHpOf(a)}</span></div>`)(escortedBy(id)) : ""}
      ${h.carrying ? `<div class="fxchips"><span class="fxchip" title="Movement halved while carrying">Carrying ${esc(h.carrying)}</span></div>` : ""}
      ${h.taken ? `<div class="fxchips"><span class="fxchip bad" title="No weapons, armor, items or spells until they collect their equipment">Equipment taken</span></div>` : ""}
      ${(h.thrownWeapons || []).length ? `<div class="fxchips"><span class="fxchip" title="Auto-recovered once no monsters are in LoS">Thrown: ${esc(h.thrownWeapons.join(", "))}</span></div>` : ""}
      ${fxChips(h)}
    </button>`;
  }).join("");
  renderZargonCard(S);
  renderMonsters();
  document.body.classList.toggle("has-ally", Object.values(S.allies || {}).some(x => x.escort));
  if (openHeroId) openHero(openHeroId);
  const L = shownLog().slice(-40);
  const box = $("log");
  box.innerHTML = L.map(e => e.h ? `<div class="h">${esc(e.m)}</div>` : `<div class="${e.z ? "z" : ""}"><span class="r">R${e.r}</span> ${esc(e.m)}</div>`).join("");
  box.scrollTop = box.scrollHeight;
}

function allyCard(hid) {
  const a = Object.values(S.allies || {}).find(x => x.escort === hid);
  if (!a) return "";
  const am = allyMeta(a), fallen = a.alive === false;
  const moving = !fallen && S.phase === "heroes" && S.active === hid && S.turn && S.turn.allyRoll != null;
  const { hp: aHp, maxHp: aMax, evasion: aEva, armor: aArm } = figureStats(a);
  const hurt = !fallen && aHp <= Math.max(1, Math.floor(aMax / 3)) && aMax > 1;
  const pt = ui.portraits[a.id] ? `<img alt="" src="${ui.portraits[a.id]}">` : `<span class="init">${esc(am.init)}</span>`;
  return `<div class="allycard${moving ? " moving" : ""}${hurt ? " hurt" : ""}${fallen ? " fallen" : ""}" data-ally="${esc(a.id)}"
      title="${esc(am.label)}: HP ${aHp}/${aMax}, Eva ${aEva}, Arm ${aArm}${fallen ? ", fallen" : `, escorted by ${esc(theHero(hid))}`}" style="--hc:${am.color}">
    <div class="pt">${pt}</div>
    <div class="stats">${statHtml("body", aHp, `HP ${aHp}/${aMax}`)}${statHtml("def", aEva, `Evasion ${aEva}, Armor ${aArm}`)}</div>
    <div class="nm">${esc(am.label)}</div>
  </div>`;
}

function pie(v, max, color) {
  const f = max > 0 ? Math.max(0, Math.min(1, v / max)) : 0, c = 11, r = 9.5;
  let wedge = "";
  if (f >= 0.999) wedge = `<circle cx="${c}" cy="${c}" r="${r}" fill="${color}"/>`;
  else if (f > 0) {
    const a = f * 2 * Math.PI, x = c + r * Math.sin(a), y = c - r * Math.cos(a);
    wedge = `<path d="M${c} ${c} L${c} ${c - r} A${r} ${r} 0 ${f > .5 ? 1 : 0} 1 ${x.toFixed(2)} ${y.toFixed(2)} Z" fill="${color}"/>`;
  }
  return `<svg viewBox="0 0 22 22" aria-hidden="true"><circle cx="${c}" cy="${c}" r="${r}" fill="rgba(255,255,255,.06)" stroke="rgba(255,255,255,.22)" stroke-width="1.5"/>${wedge}</svg>`;
}

function attackLabels(h, m, opts) {
  const name = m.name || MON_META[m.t][0];
  return opts.map(o => ({ weapon: o.weapon, label:
    o.how === "shoot" ? `Shoot ${name} (${o.weapon})` : o.how === "throw" ? `Throw ${o.weapon} at ${name}` :
    o.how === "fists" ? `Attack ${name} (Fists)` : `Attack ${name}` }));
}

// ---------- Delegated click handlers (installed once) ----------
$("board").addEventListener("click", e => {
  const target = e.target.closest("[data-bact]");
  if (!target || !S) return;
  const act = target.dataset.bact;
  if (act === "ally") {
    const to = TOPT();
    const escorted = to && to.ally ? (S.allies || {})[to.ally.id] : null;
    if (escorted) moveAlly(escorted, target.dataset.k);
  } else if (act === "move") {
    moveHero(target.dataset.k);
  } else if (act === "jump") {
    if (!ui.busy) send("jump", { hero: S.active, trap: target.dataset.trap.split(",").map(Number), to: target.dataset.to.split(",").map(Number) });
  } else if (act === "door") {
    openDoor(target.dataset.key);
  } else if (act === "monster") {
    const mid = target.dataset.mid;
    if (ui.spellTarget && ui.spellTarget.targetKind === "monster") { pickSpellTarget(mid, "monster"); return; }
    ui.selected = ui.selected === mid ? null : mid;
    requestRender();
  } else if (act === "hero") {
    if (ui.spellTarget && ui.spellTarget.targetKind === "hero") pickSpellTarget(target.dataset.hid, "hero");
  }
});

$("pending").addEventListener("click", e => {
  const a = e.target.closest("[data-show]");
  if (!a) return;
  e.preventDefault();
  showAttack(a.dataset.show);
});

$("heroes").addEventListener("click", e => {
  const b = e.target.closest("[data-hero]");
  if (!b || !S) return;
  const hid = b.dataset.hero;
  if (ui.spellTarget && ui.spellTarget.targetKind === "hero" && S.heroes[hid] && S.heroes[hid].alive) {
    pickSpellTarget(hid, "hero");
    return;
  }
  openHero(hid);
});

export { el, faceInner, FACES, reduceMotion, renderBoard, renderDice, renderSide };
