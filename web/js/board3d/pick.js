// board3d/pick.js: playing from 3D (phase 3, issue #24): the marks drawn from S.options.turn (move tiles, jump
// landings, doors to open, rings under monsters), picking what is under the pointer against invisible shapes,
// the hover label and path, and reporting clicks to the page (init's onPick). Sends nothing itself. Split out of
// board3d.js (issue #77).

import * as THREE from "three";
import { K } from "../layout.js";
import { camera, canvas, ctx, MON, opt, S, scene, wake, WALL_FULL, WALL_LOW } from "./core.js";
import { clear, unitBox } from "./materials.js";
import { models } from "./models.js";
import { figureKey } from "./figures.js";

const marks = new THREE.Group();
scene.add(marks);
let onPick = null;                        // the page's click handler (init)
let pickables = [];                       // invisible shapes the pointer is tested against
const proxyMat = new THREE.MeshBasicMaterial({ visible: false });
const tileGeo = new THREE.PlaneGeometry(.84, .84).rotateX(-Math.PI / 2);
// A square frame round a tile (a ring with four sides, turned to line up with the square), so a tile still shows
// on the pale, torch-lit floor.
const edgeGeo = new THREE.RingGeometry(.36 * Math.SQRT2, .43 * Math.SQRT2, 4, 1, Math.PI / 4).rotateX(-Math.PI / 2);
const MK = {
  reach: new THREE.MeshBasicMaterial({ color: "#f0a818", transparent: true, opacity: .42, depthWrite: false }),
  edge: new THREE.MeshBasicMaterial({ color: "#ffd04a", transparent: true, opacity: .95, depthWrite: false }),
  path: new THREE.MeshBasicMaterial({ color: "#fff4c2", transparent: true, opacity: .9, depthWrite: false }),
  jump: new THREE.MeshBasicMaterial({ color: "#3d6fe0", transparent: true, opacity: .55, depthWrite: false }),
  jumpEdge: new THREE.MeshBasicMaterial({ color: "#8fb2ff", transparent: true, opacity: .95, depthWrite: false }),
  door: new THREE.MeshBasicMaterial({ color: "#ffcf5a", transparent: true, opacity: .35, depthWrite: false }),
  near: new THREE.MeshBasicMaterial({ color: "#e0483f", transparent: true, opacity: .95, depthWrite: false, side: THREE.DoubleSide }),
  sel: new THREE.MeshBasicMaterial({ color: "#e8c25a", transparent: true, opacity: .95, depthWrite: false, side: THREE.DoubleSide }),
  spell: new THREE.MeshBasicMaterial({ color: "#5ce1e6", transparent: true, opacity: .92, depthWrite: false, side: THREE.DoubleSide }),
  chosenInner: new THREE.MeshBasicMaterial({ color: "#ffe26a", transparent: true, opacity: .98, depthWrite: false, side: THREE.DoubleSide }),
};
// Persistent warm overhead lamp (at intensity 0 when idle so WebGPU never changes light count mid-render,
// matching fireLight in lights.js). Illuminates the chosen spell target out of the dungeon shadows.
const chosenLight = new THREE.PointLight("#ffcf78", 0, 6.0, 1.4);
scene.add(chosenLight);

// Crisp gold ring (same thickness as the blue target ring) + warm overhead light on the chosen spell target.
function addChosenHalo(key, x, y) {
  const inner = new THREE.Mesh(ringFor(key), MK.chosenInner);
  inner.position.set(x + .5, .03, y + .5);
  inner.renderOrder = 3;
  inner.userData.shared = true;
  marks.add(inner);
  chosenLight.position.set(x + .5, 1.9, y + .5);
  chosenLight.intensity = 10;
}
// A ring on the floor just outside a figure's base (the active hero, a monster in reach or selected, the ally
// being moved): sized from the model's base (models[key].userData.baseR), at least the old .36, so it shows round
// a broad base too. One geometry per size, shared.
const ringGeos = new Map();
function ringFor(key) {
  const base = models[key] && opt.fig === "model" ? models[key].userData.baseR : 0;
  const r = Math.max(.36, Math.round((base + .03) * 100) / 100);
  if (!ringGeos.has(r)) ringGeos.set(r, new THREE.RingGeometry(r, r + .09, 40).rotateX(-Math.PI / 2));
  return ringGeos.get(r);
}
let reach = new Map(), reachInfo = null, pathGroup = null;

// An invisible cylinder over a figure, for picking and the hover label.
function pickProxy(g, height, info) {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(.34, .34, height, 10), proxyMat);
  m.position.y = height / 2;
  m.userData.pick = info;
  g.add(m);
  pickables.push(m);
}
function monsterProxy(g, m, height, num = null) {
  if (!(S.monsters || {})[m.id]) return;  // a killed one still standing for its burst: nothing to select
  const baseName = m.name || (MON[m.t] || {}).name || m.t;
  const name = !m.name && num ? `${baseName} ${num}` : baseName;
  const hp = m.hp ?? m.body ?? m.maxHp ?? m.maxBody;
  const maxHp = m.maxHp ?? m.maxBody ?? hp;
  const move = m.movement ?? m.move ?? 0;
  const acc = m.accuracy ?? 0;
  const pwr = m.power ?? m.attack ?? 1;
  const eva = m.evasion ?? 10;
  const arm = m.armor ?? 0;
  pickProxy(g, height, { kind: "monster", id: m.id,
    label: `${name}: HP ${hp}/${maxHp}, Move ${move}, Acc +${acc}, Pwr ${pwr}d6, Eva ${eva}, Arm ${arm}` });
}
function tile(mat, x, y, info, lift = .025, edgeMat = MK.edge) {
  const t = new THREE.Mesh(tileGeo, mat);
  t.position.set(x + .5, lift, y + .5);
  t.renderOrder = 2;
  t.userData.shared = true;               // tileGeo is shared: clear() must not dispose it
  const e = new THREE.Mesh(edgeGeo, edgeMat);
  e.position.y = .002;
  e.userData.shared = true;
  t.add(e);
  if (info) { t.userData.pick = info; pickables.push(t); }
  marks.add(t);
  return t;
}
const pathTo = (prev, from, to) => { const out = []; let k = to; while (k && k !== from) { out.unshift(k); k = prev[k]; } return out; };

// What the active hero can do, from S.options.turn (the server's list); nothing unless the page says it is the
// player's turn to click (ctx.interactive).
function buildMarks() {
  clear(marks);
  chosenLight.intensity = 0;
  reach = new Map(); reachInfo = null; pathGroup = null;
  const to = ctx.interactive && S && S.options && S.options.turn;
  const turn = S && S.turn;
  const canAct = turn && ((turn.actionsLeft ?? (!turn.actionDone ? 1 : 0)) > 0 || (turn.freeAttacks || 0) > 0);
  const near = new Set(to && (canAct || to.again) ? to.near || [] : []);
  const spellAim = !!(ctx.interactive && ctx.spellTarget);
  const spellKind = spellAim ? ctx.spellTarget.targetKind : null;
  const spellPickedId = spellAim ? ctx.spellTarget.target : null;
  for (const m of Object.values((S && S.monsters) || {})) {
    if (spellKind === "monster" && spellPickedId === m.id) {
      addChosenHalo(figureKey(m), m.x, m.y);
      continue;
    }
    const mat = spellKind === "monster"
      ? MK.spell
      : (spellAim ? null : (ctx.selected === m.id ? MK.sel : near.has(m.id) ? MK.near : null));
    if (!mat) continue;
    const r = new THREE.Mesh(ringFor(figureKey(m)), mat);
    r.position.set(m.x + .5, .02, m.y + .5);
    r.renderOrder = 2;
    r.userData.shared = true;
    marks.add(r);
  }
  if (spellKind === "hero") {
    for (const id of (S && S.order) || []) {
      const h = (S.heroes || {})[id];
      if (!h || !h.alive) continue;
      if (spellPickedId === id) {
        addChosenHalo(id, h.x, h.y);
        continue;
      }
      const r = new THREE.Mesh(ringFor(id), MK.spell);
      r.position.set(h.x + .5, .02, h.y + .5);
      r.renderOrder = 2;
      r.userData.shared = true;
      marks.add(r);
    }
  }
  if (!to || spellAim) return;
  const ally = to.ally && (S.allies || {})[to.ally.id];
  const mv = ally ? to.ally : to.move;
  if (mv) {
    const from = ally ? K(ally.x, ally.y) : K(S.heroes[S.active].x, S.heroes[S.active].y);
    reachInfo = { prev: mv.prev, from, ally: !!ally };
    for (const k of mv.ends) {
      const [x, y] = k.split(",").map(Number), n = pathTo(mv.prev, from, k).length;
      const label = ally ? `Move ${ally.name} here (${n} square${n === 1 ? "" : "s"})` : `Move here (${n} square${n === 1 ? "" : "s"})`;
      reach.set(k, tile(MK.reach, x, y, { kind: ally ? "ally" : "move", key: k, label }));
    }
    if (ally) {
      const r = new THREE.Mesh(ringFor(to.ally.id), MK.sel);
      r.position.set(ally.x + .5, .02, ally.y + .5);
      r.userData.shared = true;
      marks.add(r);
    }
  }
  for (const j of to.jumps || []) {
    const t = (S.traps || {})[K(j.trap[0], j.trap[1])];
    tile(MK.jump, j.to[0], j.to[1], { kind: "jump", trap: j.trap, to: j.to,
      label: `Jump the ${t ? t.kind : "trap"} to here (2 moves, 2–6 on d6 clears)` }, .03, MK.jumpEdge);
  }
  const WH = opt.walls === "low" ? WALL_LOW : WALL_FULL;
  for (const key of to.doors || []) {
    if ((S.doors || {})[key] !== "closed") continue;
    const [d, x, y] = key.split(":"), vert = d === "V";
    const b = new THREE.Mesh(unitBox, MK.door);
    b.scale.set(vert ? .3 : 1.02, WH + .04, vert ? 1.02 : .3);
    b.position.set(vert ? +x : +x + .5, (WH + .04) / 2, vert ? +y + .5 : +y);
    b.renderOrder = 3;
    b.userData.pick = { kind: "door", key, label: "Open this door (free)" };
    marks.add(b);
    pickables.push(b);
  }
}

const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), floorPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), hitV = new THREE.Vector3();
// What is under the pointer: the nearest pickable shape, else the floor square if it is a move tile.
function pickAt(clientX, clientY) {
  const r = canvas.getBoundingClientRect();
  ndc.set((clientX - r.left) / r.width * 2 - 1, -(clientY - r.top) / r.height * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const hit = ray.intersectObjects(pickables, false)[0];
  if (hit) return hit.object.userData.pick;
  if (ray.ray.intersectPlane(floorPlane, hitV)) {
    const t = reach.get(K(Math.floor(hitV.x), Math.floor(hitV.z)));
    if (t) return t.userData.pick;
  }
  return null;
}
const ACTS = new Set(["move", "ally", "jump", "door", "monster", "hero"]);

// Hover: a label by the pointer, a pointer cursor over what can be clicked, the path to a hovered move tile.
const hoverEl = document.createElement("div");
hoverEl.className = "hover3d";
Object.assign(hoverEl.style, { position: "absolute", pointerEvents: "none", display: "none", zIndex: 4, padding: "3px 8px",
  borderRadius: "6px", background: "rgba(18,15,22,.9)", border: "1px solid #d1a84c", color: "#f2ebdb", font: "600 13px system-ui, sans-serif", whiteSpace: "nowrap" });
let hoverAt = null, hoverKey = null;
function hover() {
  if (!hoverAt) return;
  const p = pickAt(hoverAt.x, hoverAt.y);
  const heroClickable = !!(ctx.spellTarget && ctx.spellTarget.targetKind === "hero");
  const clickable = p && ACTS.has(p.kind) && (p.kind !== "hero" || heroClickable);
  canvas.style.cursor = clickable ? "pointer" : "";
  if (p && p.label) {
    const r = canvas.getBoundingClientRect();
    let suffix = "";
    if (p.kind === "monster") {
      suffix = ctx.spellTarget && ctx.spellTarget.targetKind === "monster"
        ? (ctx.spellTarget.target === p.id ? " (chosen)" : " (click to target)")
        : (ctx.selected === p.id ? " (selected)" : " (click to select)");
    } else if (p.kind === "hero" && heroClickable) {
      suffix = ctx.spellTarget.target === p.id ? " (chosen)" : " (click to target)";
    }
    hoverEl.textContent = p.label + suffix;
    hoverEl.style.left = (hoverAt.x - r.left + canvas.offsetLeft + 14) + "px";
    hoverEl.style.top = (hoverAt.y - r.top + canvas.offsetTop + 12) + "px";
    hoverEl.style.display = "block";
  } else hoverEl.style.display = "none";
  const k = p && (p.kind === "move" || p.kind === "ally") ? p.key : null;
  if (k === hoverKey) return;
  hoverKey = k;
  if (pathGroup) { marks.remove(pathGroup); pathGroup = null; }
  if (k && reachInfo) {
    pathGroup = new THREE.Group();
    for (const sq of pathTo(reachInfo.prev, reachInfo.from, k)) {
      const [x, y] = sq.split(",").map(Number);
      const t = new THREE.Mesh(tileGeo, MK.path);
      t.position.set(x + .5, .03, y + .5);
      t.scale.setScalar(.6);
      t.renderOrder = 3;
      t.userData.shared = true;
      pathGroup.add(t);
    }
    marks.add(pathGroup);
  }
  wake();
}
// A click is a press and release without dragging (a drag orbits the camera).
let downAt = null;
canvas.addEventListener("pointerdown", e => { downAt = e.button === 0 ? { x: e.clientX, y: e.clientY } : null; });
canvas.addEventListener("pointerup", e => {
  if (!downAt || e.button !== 0 || Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 6) return;
  downAt = null;
  const p = pickAt(e.clientX, e.clientY);
  if (p && ACTS.has(p.kind) && onPick) onPick(p);
});
canvas.addEventListener("pointermove", e => { hoverAt = { x: e.clientX, y: e.clientY }; wake(150); });
canvas.addEventListener("pointerleave", () => { hoverAt = null; hoverKey = null; hoverEl.style.display = "none"; canvas.style.cursor = ""; });

// Where a board point is on the screen (client pixels): for the tests, which click real squares and doors.
function screenOf(x, z, y = 0) {
  const v = new THREE.Vector3(x, y, z).project(camera), r = canvas.getBoundingClientRect();
  return { x: r.left + (v.x + 1) / 2 * r.width, y: r.top + (1 - v.y) / 2 * r.height };
}

// update: a new state forgets the hovered tile, so its path is drawn again.
function clearHover() { hoverKey = null; }
// init: the page's click handler.
function setOnPick(f) { onPick = f; }

export { buildMarks, clearHover, hover, hoverEl, marks, monsterProxy, pickables, pickAt, pickProxy, proxyMat, reach, ringFor, screenOf, setOnPick };
