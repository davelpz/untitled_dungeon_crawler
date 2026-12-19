// board/fx.js: Combat animation (state.fx), the battle panel, toasts and hero fall / rise effects.
// Split out of the single board.js (issue #8); the modules share state through core.js.
import { $, CS, esc, figMeta, H, HERO_META, MON_META, parseDoor, requestRender, S, shownHero, T, ui } from "./core.js";
import { defend } from "./turn.js";
import { el, faceInner, FACES, reduceMotion, renderBoard, renderSide } from "./view.js";
import { combatLine, narrationDone, prefetch, say, who } from "./voice.js";
import { fx3d } from "./view3d.js";
import { sfx, steps } from "./sfx.js";
import { clearDiceThrow, throwDice } from "./diceroll.js";

// ---------- Combat FX ----------
// state.fx = { id, ts, ev: [event...] }. Every open board plays a new id once. Events:
//  attack  (hero hits monster): a, d, atk[], def[], hits, dmg, kill, left
//  mattack (monster hits hero, written by Zargon): a, d, atk[], hits
//  defend  (hero defends): a (monster or null), d, hits, def[], dmg, fell, left
//  move    (a monster moves on Zargon's turn): a (where it started), to, path? (the squares it stepped through,
//          sent only over explored squares). No battle panel; the 3D view walks the monster along it.
// a / d = { k: "h"|"m", id, t?, name?, x, y }
//
// The 3D view (view3d.js fx3d) gets the same board effects at the same moments: lunge, flash, float, burst, a shot
// for a ranged attack, and the moves. held: what the 3D view should still show as it was until its effect plays:
// a monster on its old square until its move plays (moves), a slain monster until its burst (ghosts).
const held = { moves: {}, ghosts: {} };
let lastFxId, fxQ = [], fxBusy = false, fxSkip = null; const lunges = {};
function lungeOf(key) {
  const l = lunges[key]; if (!l) return null;
  const dt = performance.now() - l.t; return dt < T(520) ? { dx: l.dx, dy: l.dy, ms: Math.max(1, Math.round(dt)) } : null;
}
function fxWho(w) {
  if (!w) return { label: "Unknown", color: "#555", init: "?" };
  if (w.k === "h") { const hm = HERO_META[w.id]; return { label: hm.label, color: hm.color, init: hm.init }; }
  if (w.k === "a") { const am = figMeta(w.id); return { label: am.label, color: am.color, init: am.init }; }
  const mm = MON_META[w.t] || ["Monster", "?"]; return { label: w.name || mm[0], color: w.name ? "#1f4d2c" : "#2f6a3c", init: mm[1] };
}
// Each hero's Body, life and lasting effects as of the last update, for holding them as they were (below).
let seenHeroes = null;
// The monsters of the last update and of the one before it (a spell's target as it last stood: holdSpell).
let seenMonsters = {}, beforeMonsters = {};
let seenState = null, beforeState = null;      // and the whole state, for a door the Genie opens
function lastSeen() {
  const before = seenHeroes;
  beforeMonsters = seenMonsters;
  beforeState = seenState; seenState = S;
  seenMonsters = (S && S.monsters) || {};
  seenHeroes = {};
  for (const [id, h] of Object.entries((S && S.heroes) || {})) {
    const hp = h.hp ?? h.body;
    seenHeroes[id] = { hp, body: hp, alive: !!h.alive, effects: h.effects };
  }
  return before;
}
// A hero being struck is drawn as they were (their Body, still standing) until the battle panel shows the blow:
// the result slams in, the hold is let go and the board redraws, so the portrait loses its Body, or the hero falls
// and the "has fallen" banner comes, at that moment (Dave, 12 Dec 2026: the portrait told the outcome while the
// Defend dice still rolled). Everything that draws a hero reads through core.js shownHero / shownState.
function releaseHero(id) {
  if (!(id in ui.heldHeroes)) return;
  delete ui.heldHeroes[id];
  requestRender();
}
// A spell's result waits for its fire or light: the target monster's Body, the log lines after the cast, and the
// tray's resist roll (core.js ui). playSpell shows each when its moment comes; letGo drops whatever is left.
// struck: who an event strikes, each {d, dmg, kill, fell, resist, ...}: the event itself, or its `hits` for a spell at
// everybody in its way (Firestorm, Lightning Bolt).
const struck = e => e.hits ? (e.type === "spell" ? e.hits : [e]) : e.d ? [e] : [];
function holdSpell(e) {
  for (const { d } of struck(e)) {
    const m = d.k === "m" && beforeMonsters[d.id];
    if (m && !(d.id in ui.heldMonsters)) ui.heldMonsters[d.id] = { ...m, x: d.x, y: d.y };     // it may have moved first
  }
  // A summoned monster is not there until its smoke rises; the caster of Escape still is, until its own has.
  for (const d of e.placed || []) ui.heldMonsters[d.id] = null;
  if (e.fx === "escape" && beforeMonsters[e.a.id]) ui.heldMonsters[e.a.id] = { ...beforeMonsters[e.a.id], x: e.a.x, y: e.a.y };
  if (e.door && beforeState) ui.heldBoard = beforeState;
  if (e.line) ui.heldLog.push(e.line);
  if (e.resist || e.roll) ui.heldDice = true;
}
function releaseFigure(d) {
  if (d.k === "h") delete ui.heldHeroes[d.id]; else delete ui.heldMonsters[d.id];
  requestRender();
}
function releaseSpell(e) {
  for (const { d } of struck(e)) releaseFigure(d);
  const i = ui.heldLog.indexOf(e.line);
  if (i >= 0) ui.heldLog.splice(i, 1);
  requestRender();
}
function letGo() { ui.heldBoard = null; ui.heldHeroes = {}; ui.heldMonsters = {}; ui.heldLog = []; ui.heldDice = false; }
function checkFx() {
  const before = lastSeen();
  const f = S && S.fx; if (!f || !f.id) return;
  const first = lastFxId === undefined;
  if (f.id === lastFxId) return;
  lastFxId = f.id;
  if (Date.now() - (f.ts || 0) > (first ? 15000 : 60000)) return;
  // fxId: which update the event came in. Not "fx": a spell event's own fx names its animation (playSpell).
  const evs = (f.ev || []).map(e => ({ ...e, fxId: f.id }));
  for (const e of evs) {
    if (e.type === "move" && e.a) held.moves[e.a.id] = [e.a.x, e.a.y];
    if (e.type === "attack" || e.type === "spell") for (const h of struck(e)) if (h.kill && h.d) held.ghosts[h.d.id] = h.d;
    // A spell's target hero (wounded, felled or healed): drawn as they were until the spell lands (playSpell).
    if (e.type === "spell") for (const { d } of struck(e)) if (d.k === "h" && before && before[d.id] && !(d.id in ui.heldHeroes))
      ui.heldHeroes[d.id] = before[d.id];
    if (e.type === "spell") holdSpell(e);
    // A hero's Defend roll or passive-defense monster attack: hold them as they were before this update until its result shows.
    if ((e.type === "defend" || (e.type === "mattack" && e.d20 != null)) && e.d && e.d.k === "h" && before && before[e.d.id] && !(e.d.id in ui.heldHeroes))
      ui.heldHeroes[e.d.id] = before[e.d.id];
  }
  // Tie each legacy Zargon attack to its pending defense, so the next attack waits until that defense is rolled.
  const claimed = new Set();
  for (const e of evs) if (e.type === "mattack" && e.d20 == null && (e.hits ?? 0) > 0) {
    if (!e.pid) { const p = (S.pending || []).find(p => !claimed.has(p.id) && p.mid === (e.a && e.a.id) && p.hero === (e.d && e.d.id)); if (p) e.pid = p.id; }
    if (e.pid) { claimed.add(e.pid); fxUnplayed.add(e.pid); }
  }
  const rest = [];
  for (const e of evs) {
    if (e.type === "defend" && defWaiter && (e.pid ? e.pid === defWaiter.pid : true)) { const w = defWaiter; defWaiter = null; w.res(e); }
    else rest.push(e);
  }
  if (rest.length && rest.every(e => e.type === "defend")) fxQ.unshift(...rest); else fxQ.push(...rest);
  if (!fxBusy && fxQ.length) nextFx();
}
// The open panel waits here for the defense roll of the attack it shows (from the panel button or the sidebar).
let defWaiter = null;
function waitDefense(pid) {
  return new Promise(res => {
    defWaiter = { pid, res };
    const tick = () => {
      if (!defWaiter || defWaiter.pid !== pid) return;
      if (!S || !(S.pending || []).some(p => p.id === pid)) {
        setTimeout(() => { if (defWaiter && defWaiter.pid === pid) { defWaiter = null; res(null); } }, 400);
        return;
      }
      setTimeout(tick, 250);
    };
    tick();
  });
}
// After a reload, or for an attack Zargon sent without an animation: reopen the panel for the first open defense.
const resumedPids = new Set();
// Safety net from the sidebar: reopen the battle panel for an open defense if it is not on screen.
function showAttack(pid) {
  const box = $("cbx");
  if (!box.hidden && box.classList.contains("show")) return;
  fxQ.length = 0; defWaiter = null; fxBusy = false;
  held.moves = {}; held.ghosts = {}; letGo();
  resumedPids.delete(pid); fxUnplayed.delete(pid);
  maybeResume();
}
function maybeResume() {
  if (fxBusy || !S) return;
  const p = (S.pending || [])[0];
  const ally = p && p.ally ? (S.allies || {})[p.hero] : null;
  if (!p || resumedPids.has(p.id) || fxUnplayed.has(p.id) || !(S.heroes[p.hero] || ally)) return;
  resumedPids.add(p.id);
  const m = (S.monsters || {})[p.mid], h = S.heroes[p.hero] || ally;
  fxQ.push({ type: "mattack", resume: true, pid: p.id, hits: p.hits,
    a: m ? { k: "m", id: m.id, t: m.t, name: m.name || null, titled: m.titled, x: m.x, y: m.y } : null, d: { k: ally ? "a" : "h", id: p.hero, x: h.x, y: h.y } });
  nextFx();
}
// pending ids whose attack animation has not finished yet: their Defend button stays locked
const fxUnplayed = new Set();
function pendingReady(pid) { return !fxUnplayed.has(pid); }
function waitPending(pid) {
  return new Promise(res => {
    const tick = () => { if (!S || !(S.pending || []).some(p => p.id === pid)) res(); else setTimeout(tick, 200); };
    tick();
  });
}
function nextFx() {
  let e = fxQ.shift(); const box = $("cbx");
  // Skip attack animations whose defense was cancelled (their target fell to an earlier attack).
  while (e && e.type === "mattack" && e.pid && !e.resume && (e.hits ?? 0) > 0 && S && !(S.pending || []).some(p => p.id === e.pid)) { fxUnplayed.delete(e.pid); e = fxQ.shift(); }
  if (!e) {
    fxBusy = false;
    if (S) { maybeResume(); if (fxBusy) return; }     // another defense still open: reopen the panel for it
    box.classList.remove("show"); setTimeout(() => { if (!fxBusy) box.hidden = true; }, 200);
    // The battle is over: let go of anything still held, and draw what waited for it (a quest note: main.js).
    letGo();
    if (S) requestRender();
    return;
  }
  fxBusy = true;
  const after = () => {
    if (e.pid) { fxUnplayed.delete(e.pid); if (S) renderSide(); }
    setTimeout(nextFx, 120);
  };
  // A scroll or card first, then whatever Zargon is saying (he announces, then acts), then the animation.
  waitOverlays().then(narrationDone).then(() => playFx(e)).then(after, after);
}
// Hold combat animations while a card reveal or quest-note scroll is up, so the overlay never hides them.
function overlayUp() { return !$("cardView").hidden || !$("qnote").hidden || !$("title").hidden; }
function waitOverlays() {
  return new Promise(res => {
    const tick = () => { if (overlayUp()) setTimeout(tick, 150); else res(); };
    setTimeout(tick, 80);          // the reveal for the same update opens a moment after the animation is queued
  });
}
function fxWait(ms) { return new Promise(res => { const t = setTimeout(res, ms); fxSkip = () => { clearTimeout(t); res(); }; }); }
function dieSpan(f) { const s = document.createElement("span"); s.className = "die"; s.innerHTML = faceInner(f); return s; }
async function tumbleDice(holder, faces, mark, glow, skipped) {
  holder.innerHTML = "";
  const spans = faces.map(f => { const s = dieSpan(FACES[Math.floor(Math.random()*6)]); holder.appendChild(s); return s; });
  if (!faces.length) return;
  const land = (s, f) => { s.innerHTML = faceInner(f); s.classList.remove("tumble"); s.classList.add("landed"); if (f === mark) s.classList.add(glow); };
  sfx("dice", { gain: .8, gap: 150 });
  if (skipped() || reduceMotion()) { spans.forEach((s, i) => land(s, faces[i])); return; }
  spans.forEach(s => s.classList.add("tumble"));
  const iv = setInterval(() => spans.forEach(s => { if (s.classList.contains("tumble")) s.innerHTML = faceInner(FACES[Math.floor(Math.random()*6)]); }), 70);
  for (let i = 0; i < spans.length; i++) {
    await fxWait(T(i === 0 ? 560 : 110));
    if (skipped()) { clearInterval(iv); spans.forEach((s, j) => land(s, faces[j])); return; }
    land(spans[i], faces[i]);
  }
  clearInterval(iv);
}
function numDieSpan(val, kind) {
  const s = document.createElement("span");
  s.className = `die ${kind}`;
  s.textContent = String(val);
  return s;
}
async function tumbleNums(holder, values, sides, kind, glowFn, skipped) {
  holder.innerHTML = "";
  const spans = values.map(() => { const s = numDieSpan(1 + Math.floor(Math.random() * sides), kind); holder.appendChild(s); return s; });
  if (!values.length) return;
  const land = (s, v) => { s.textContent = String(v); s.classList.remove("tumble"); s.classList.add("landed"); const g = glowFn && glowFn(v); if (g) s.classList.add(g); };
  sfx("dice", { gain: .8, gap: 150 });
  if (skipped() || reduceMotion()) { spans.forEach((s, i) => land(s, values[i])); return; }
  spans.forEach(s => s.classList.add("tumble"));
  const iv = setInterval(() => spans.forEach(s => { if (s.classList.contains("tumble")) s.textContent = String(1 + Math.floor(Math.random() * sides)); }), 70);
  for (let i = 0; i < spans.length; i++) {
    await fxWait(T(i === 0 ? 520 : 110));
    if (skipped()) { clearInterval(iv); spans.forEach((s, j) => land(s, values[j])); return; }
    land(spans[i], values[i]);
  }
  clearInterval(iv);
}
function fxFloat(x, y, text, color) {
  fx3d.float(x, y, text, color);
  const t = fxSvg("text", { x: (x+.5)*CS, y: (y+.5)*CS - 20, "text-anchor": "middle", "font-size": 22, fill: color, class: "fx-float" }); t.textContent = text;
  setTimeout(() => t.remove(), T(1500));
}
function fxFlash(x, y, color) {
  fx3d.flash(x, y, color);
  sfx({ "#e0483f": "hit", "#5fbf73": "block" }[color] || "", { gap: 120 });
  // Everything is drawn around a local origin inside a translated group, so scale/rotate pivot on the square's centre.
  const g = fxSvg("g", { transform: `translate(${(x+.5)*CS},${(y+.5)*CS})` });
  fxSvg("circle", { cx: 0, cy: 0, r: 17, fill: "none", stroke: color, "stroke-width": 5, class: "fx-flash" }, g);
  setTimeout(() => g.remove(), T(700));
}
function fxBurst(w) {
  delete held.ghosts[w.id];
  sfx("slay");
  fx3d.burst(w);
  const who = fxWho(w);
  const g = fxSvg("g", { transform: `translate(${(w.x+.5)*CS},${(w.y+.5)*CS})` });
  const crack = fxSvg("g", { class: "fx-crack" }, g);
  fxSvg("circle", { cx: 0, cy: 0, r: 16, fill: who.color, stroke: "#0f2416", "stroke-width": 2.5 }, crack);
  fxSvg("path", { d: "M-9 -12 L-2 -2 L-7 4 L3 13 M-2 -2 L9 -6", stroke: "#f2ebdb", "stroke-width": 2, fill: "none" }, crack);
  for (let i = 0; i < 16; i++) {
    const a = (i / 16) * Math.PI * 2 + Math.random() * .4, d = 30 + Math.random() * 30;
    const sz = 4 + Math.random() * 5;
    fxSvg("rect", { x: -sz/2, y: -sz/2, width: sz, height: sz, fill: i % 3 ? who.color : "#f2ebdb", class: "fx-frag",
      style: `--fx:${(Math.cos(a)*d).toFixed(1)}px;--fy:${(Math.sin(a)*d).toFixed(1)}px;--fr:${Math.round(Math.random()*360)}deg;animation-delay:${T(180 + Math.random()*80)}ms` }, g);
  }
  setTimeout(() => g.remove(), T(1200));
}
function fxLunge(a, d) {
  if (a && a.genie) { sfx("swing", { rate: .7 }); fx3d.strike(); return; }        // the hero who called him stays put
  if (a && d) sfx(a.ranged ? "shot" : "swing", { gain: .7 });
  if (a && d && a.ranged) fx3d.shot(a, d);
  if (!a || !d || a.ranged) return;      // shooting or throwing: nobody steps forward
  fx3d.lunge(a, d);
  const dx = Math.sign(d.x - a.x) * CS * .38, dy = Math.sign(d.y - a.y) * CS * .38;
  lunges[(a.k === "h" ? "h:" : "m:") + a.id] = { dx, dy, t: performance.now() };
  renderBoard(); setTimeout(() => { if (S) renderBoard(); }, T(560));
}
// A spell with an animation (the server's "spell" event, hqgm/rules/spells.py), played once its card is closed
// (Dave, 14 Dec 2026: the card used to hide the monster falling). The fire flies or rises in 3D, the resist dice
// are thrown, then the target shows what happened: the wound, the fall, the healing. No battle panel: the card
// already said which spell it was.
// What a spell that does no damage says over its target when it holds, with the sound of it (issue #146).
function fxSvg(tag, attrs, parent) { return el(tag, attrs, parent || $("fxsvg")); }
const LASTING = { tempest: { word: "STAGGERED (-1 ACTION)", sound: ["swing", { rate: .55 }] }, sleep: { word: "ASLEEP" },
  swiftWind: { word: "SWIFT WIND", sound: ["swing", { rate: 1.3 }] }, veil: { word: "VEIL OF MIST", sound: ["swing", { rate: .5 }] },
  rockWalk: { word: "THROUGH ROCK", sound: ["block", { rate: .5 }] },
  rockSkin: { word: "ROCK SKIN", sound: ["block", { rate: .7 }] }, courage: { word: "COURAGE" },
  fear: { word: "AFRAID", sound: ["swing", { rate: .4 }] }, command: { word: "COMMANDED", sound: ["swing", { rate: .6 }] },
  dreadlights: { word: "DREADLIGHTS", sound: ["swing", { rate: .8 }] }, grasp: { word: "HELD", sound: ["block", { rate: .4 }] },
  cloudOfDread: { word: "PARALYZED", sound: ["swing", { rate: .35 }] } };
// What one figure shows when the spell is done with it: slain, hurt or unharmed.
function showHit({ d, dmg, kill, resist, roll, took }) {
  if (kill) { fxFlash(d.x, d.y, "#ffcf5a"); fxBurst(d); }
  else if (dmg) { fxFlash(d.x, d.y, "#e0483f"); fxFloat(d.x, d.y, `-${dmg}`, "#ff8a80"); }
  else { fxFlash(d.x, d.y, "#5fbf73"); fxFloat(d.x, d.y, resist || roll || took === false ? "RESISTED" : "NO EFFECT", "#8fe0a0"); }
}
// A spell at everybody in its way (Firestorm, Lightning Bolt; issue #146): the fire or the bolt first, then what it did.
// With resist rolls (Firestorm) the monsters burn together, then each hero's dice are thrown in turn, under their name;
// the room goes on burning until the last of them (hold). Without (Lightning Bolt) everybody is struck at once.
const HERO_ROLL = 2300;                    // ms for one hero: the dice (as playSpell) and a look at the result
async function playAreaSpell(e) {
  const rolls = e.hits.filter(h => h.d.k === "h" && h.resist), atOnce = e.hits.filter(h => !rolls.includes(h));
  const lasting = LASTING[e.fx];             // Cloud of Dread: no damage, a word over each hero it holds
  const targetAt = e.at || (e.hits[0] && e.hits[0].d ? [e.hits[0].d.x, e.hits[0].d.y] : [e.a.x, e.a.y]);
  const at = e.at || e.fx === "fireball" ? targetAt : [e.a.x, e.a.y];
  await fx3d.look(at[0], at[1]);
  if (lasting) sfx(...lasting.sound); else sfx(e.fx === "lightning" ? "shot" : "hit", { gap: 120 });
  await fx3d.spell({ fx: e.fx, from: [e.a.x, e.a.y], at, path: e.path, area: e.area, hold: T(HERO_ROLL) * rolls.length });
  const firstD6 = atOnce.find(h => h.hit && h.d6 && h.d6.length);
  if (firstD6) {
    const landMs = throwDice(firstD6.d6, { flyMs: 900, holdMs: 1100 });
    await fxWait(landMs + T(400));
  }
  for (const h of atOnce) {
    if (lasting && h.took !== false) fxFloat(h.d.x, h.d.y, lasting.word, "#e8dcc0");
    else if (h.d20 != null && !h.hit) fxFloat(h.d.x, h.d.y, "MISS", "#d8d2de");
    else showHit(h);
    releaseFigure(h.d);
  }
  if (atOnce.length) await fxWait(T(700));
  for (const h of rolls) {
    fxFloat(h.d.x, h.d.y, fxWho(h.d).label.toUpperCase(), "#e8dcc0");       // whose dice these are
    throwDice(h.resist);
    await fxWait(T(1600));
    showHit(h);
    releaseFigure(h.d);
    await fxWait(T(HERO_ROLL - 1600));
  }
  releaseSpell(e);                         // the log, now that everybody has rolled
}
// The tray shows the last roll only: another cast still to play keeps its own roll hidden.
function showTray() { if (!fxQ.some(q => q.type === "spell" && (q.resist || q.roll))) ui.heldDice = false; }
// A summoning (issue #146): the die that says who comes, then smoke on each square, one after the other, and the
// monsters climb out of it.
const SUMMON_GAP = 220;                    // ms between one monster and the next
async function playSummon(e) {
  await fx3d.look(e.a.x, e.a.y);
  throwDice(e.roll);
  await fxWait(T(2100));                   // longer than a resist roll: the die must be gone before the smoke starts
  showTray();
  sfx("swing", { rate: .45 });
  await fx3d.spell({ fx: e.fx, from: [e.a.x, e.a.y], at: [e.a.x, e.a.y], squares: e.placed.map(d => [d.x, d.y]), gap: SUMMON_GAP });
  for (const d of e.placed) { fx3d.rise(d); releaseFigure(d); await fxWait(SUMMON_GAP); }
  releaseSpell(e);
  await fxWait(T(1000));
}
// Escape: the caster sinks away in black smoke. The event does not say where to, and neither does anything here. Only
// when the caster is in game/state again (it fled to a room that is open already, for all to see) does it rise there.
async function playEscape(e) {
  const at = [e.a.x, e.a.y];
  await fx3d.look(...at);
  sfx("swing", { rate: .45 });
  await fx3d.spell({ fx: "escape", from: at, at, id: e.a.id });
  ui.heldMonsters[e.a.id] = null;
  requestRender();
  await fxWait(T(1000));
  const now = ((S && S.monsters) || {})[e.a.id];
  if (now) {
    await fx3d.look(now.x, now.y);
    await fx3d.spell({ fx: "summon", from: [now.x, now.y], at: [now.x, now.y], squares: [[now.x, now.y]], gap: 0 });
    fx3d.rise(e.a);
  }
  releaseFigure(e.a);
  releaseSpell(e);
  await fxWait(T(700));
}
// The Genie: he rises over the monster, and the attack that follows in the queue is his (fxLunge); or beside the door,
// which he strikes open: until then the 3D board shows the map as it was.
async function playGenie(e) {
  const door = e.door ? parseDoor(e.door) : null;
  // A door is on the left (V) or top (H) edge of its square.
  const at = door ? [door.x - (door.d === "V" ? .5 : 0), door.y - (door.d === "H" ? .5 : 0)] : e.at;
  await fx3d.look(...at);
  sfx("swing", { rate: .5 });
  await fx3d.spell({ fx: "genie", from: [e.a.x, e.a.y], at, door: door && door.d });
  if (!door) return;
  fx3d.strike();
  await fxWait(260);
  ui.heldBoard = null;
  sfx("hit", { rate: .7 });
  releaseSpell(e);
  await fxWait(T(1200));
}
async function playSpell(e) {
  if (e.fx === "genie") return playGenie(e);
  if (e.hits) return playAreaSpell(e);
  if (e.placed) return playSummon(e);
  if (e.fx === "escape") return playEscape(e);
  const d = e.d, lasting = LASTING[e.fx];
  await fx3d.look(d.x, d.y);
  if (lasting) { if (lasting.sound) sfx(...lasting.sound); }
  else if (e.fx !== "heal") sfx("hit", { gap: 120 });
  await fx3d.spell({ fx: e.fx, from: [e.a.x, e.a.y], at: [d.x, d.y], dread: e.a.k === "m", id: d.id, took: e.took, item: e.item });
  const thrown = e.resist && e.resist.length ? e.resist : e.roll;      // a resist roll, or Channel Dread's die
  if (thrown && thrown.length) {
    throwDice(thrown);
    await fxWait(T(1600));
    showTray();
  } else if (e.d20 != null && e.hit && e.d6 && e.d6.length) {
    // Offensive GDD spell (Firebolt, Frost Dart, Stone Fist, Wind Blast, Dread Ball of Flame): throw 3D damage d6!
    const landMs = throwDice(e.d6, { flyMs: 900, holdMs: 1100 });
    await fxWait(landMs + T(450));
    showTray();
  }
  if (e.fx === "heal") {
    if (e.healed) fxFloat(d.x, d.y, `+${e.healed}`, "#8fe0a0");
  } else if (e.d20 != null && !e.hit) {
    fxFloat(d.x, d.y, "MISS", "#d8d2de");
  } else if (lasting && e.took !== false) {
    if (e.dmg) { showHit(e); await fxWait(T(500)); }    // Creeping Grasp hurts as it holds
    fxFloat(d.x, d.y, lasting.word, "#e8dcc0");          // the look that stays comes with releaseSpell
  } else if (e.item) {
    fxFlash(d.x, d.y, "#c8641e");                        // Rust: the sword or helmet is gone
    fxFloat(d.x, d.y, `${e.item.toUpperCase()} RUSTS AWAY`, "#f0a060");
  } else showHit(e);
  releaseSpell(e);                         // the Body marks, the log, and a hero's portrait or fall, now
  await fxWait(T(700));
}
async function playFx(e) {
  if (e.type === "spell") return playSpell(e);
  // Zargon's turn in 3D: the camera first glides to where it happens (a monster's walk: the middle of its route;
  // an attack or a Defend roll: the hero), when that is off to one side. The heroes' own attacks happen where the
  // camera already follows them.
  const route = e.type === "move" ? (e.path && e.path.length ? e.path : (e.a && e.to ? [[e.a.x, e.a.y], e.to] : null)) : null;
  if (route) await fx3d.look((route[0][0] + route[route.length - 1][0]) / 2, (route[0][1] + route[route.length - 1][1]) / 2);
  else if ((e.type === "mattack" || e.type === "defend") && e.d) await fx3d.look(e.d.x, e.d.y);
  if (e.type === "move") {               // no battle panel: the monster walks in 3D (2D shows it there already)
    delete held.moves[e.a.id];
    const n = e.path ? e.path.length - 1 : 1;
    steps(n, 150);                       // its feet, a square at a time (fx3d.move walks 150 ms a square)
    await fx3d.move(e);
    return;
  }
  fx3d.aim(e.a, e.d);                    // in 3D a monster in this battle turns to the one it fights, now
  const box = $("cbx"); let skipped = false; const isSkipped = () => skipped;
  box.onclick = () => { skipped = true; clearDiceThrow(); if (fxSkip) fxSkip(); };
  const A = fxWho(e.a), D = fxWho(e.d);
  const tokHtml = w => `<span class="tok" style="background:${w.color}">${esc(w.init)}</span>`;
  box.className = "cbx " + ((e.d && e.d.y < H/2) ? "bottom" : "top");
  box.innerHTML = `<span class="skip">click to skip</span>
    <div class="row">
      <div class="col"><div class="who">${tokHtml(A)}${esc(A.label)}</div><div class="dd" id="cbA"></div><div class="note" id="cbAn"></div></div>
      <div class="vs">VS</div>
      <div class="col"><div class="who">${tokHtml(D)}${esc(D.label)}</div><div class="dd" id="cbD"></div><div class="note" id="cbDn"></div></div>
    </div>
    <div class="dmgrow" id="cbDmgRow" hidden><div class="dmglbl" id="cbDmgLbl"></div><div class="dd" id="cbDmg"></div><div class="note" id="cbDmgNote"></div></div>
    <div class="res" id="cbR"></div><div class="sub" id="cbS"></div>`;
  box.hidden = false; void box.offsetWidth; box.classList.add("show");
  const cbA = $("cbA"), cbD = $("cbD"), R = $("cbR"), Sb = $("cbS");
  let res = "", cls = "", sub = "", boardFx = () => {}, mHits = 0;
  // The call-out is known before the dice land (the result came with the event): have the server make it
  // while they tumble, so it plays the moment they stop.
  if (!e.resume) prefetch(combatLine(e.type, e, e.type === "mattack" ? (e.hits ?? (e.atk || []).filter(f => f === "skull").length) : e,
                                     `${e.fxId}:${e.pid || ""}:${e.type}`));
  if ((e.type === "attack" || e.type === "mattack") && e.d20 != null) {
    const atkSrc = e.source ? `${e.source} · ` : "";
    const defArm = e.armor != null && e.armor > 0 ? ` · Arm ${e.armor}` : "";
    // Stage 1: Show defender's passive Evasion right away (never spoils hit/miss) and roll d20 Hit Check.
    cbD.innerHTML = `<span class="die eva landed">${e.evasion}</span>`;
    $("cbAn").textContent = `${atkSrc}Hit Check: 1d20 + ${e.accuracy}`;
    $("cbDn").textContent = `Evasion ${e.evasion}${defArm}`;
    await tumbleNums(cbA, [e.d20], 20, "d20", () => e.crit ? "crit" : (e.hit ? "hit" : "miss"), isSkipped);
    $("cbAn").textContent = `${atkSrc}${e.d20} + ${e.accuracy} = ${e.hitTotal} vs Eva ${e.evasion}`;
    if (e.hit && (e.d6 || []).length) {
      // Stage 2: Dedicated Damage Roll (3D red d6 cubes flying across the board + red d6 dice rolling in the panel).
      const dmgRow = $("cbDmgRow"), cbDmg = $("cbDmg"), cbDmgLbl = $("cbDmgLbl"), cbDmgNote = $("cbDmgNote");
      R.textContent = e.crit ? "CRITICAL HIT!" : "HIT!";
      R.className = "res " + (e.crit ? "kill" : "hit") + " slam";
      await fxWait(skipped ? 0 : T(320));
      R.className = "res";
      dmgRow.hidden = false;
      cbDmgLbl.textContent = e.crit ? `CRITICAL DAMAGE (${e.d6.length}d6 · Ignores Armor)` : `DAMAGE ROLL (${e.d6.length}d6)`;
      cbDmgNote.textContent = "Rolling damage...";
      const landMs = (skipped || reduceMotion()) ? 0 : throwDice(e.d6, { avoid: box, flyMs: 900, holdMs: 1300 });
      await tumbleNums(cbDmg, e.d6, 6, "d6", () => e.crit ? "crit" : "hit", isSkipped);
      if (!skipped && landMs > 0) {
        const panelMs = T(520 + 110 * Math.max(0, e.d6.length - 1));
        if (landMs > panelMs) await fxWait(landMs - panelMs);
      }
      const sumTxt = e.d6.length > 1 ? `${e.rawDamage} (${e.d6.join("+")})` : `${e.rawDamage}`;
      const armTxt = e.crit ? " (ignores Armor)" : (e.armor ? ` - ${e.armor} Armor` : "");
      cbDmgNote.textContent = `${sumTxt}${armTxt} = ${e.dmg} damage`;
    }
    if (!e.hit) {
      res = "MISS"; cls = "miss"; sub = `Rolled ${e.hitTotal} vs Evasion ${e.evasion}`;
      boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => fxFloat(e.d.x, e.d.y, "MISS", "#d8d2de"), T(220)); };
    } else if (e.type === "attack" && e.kill) {
      res = e.crit ? "CRITICAL KILL!" : "DESTROYED!"; cls = "kill"; sub = `${A.label} slays ${who(e.d, D)} (${e.dmg} dmg)`;
      boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => { fxFlash(e.d.x, e.d.y, "#ffcf5a"); fxBurst(e.d); }, T(200)); };
    } else if (e.type === "mattack" && e.fell) {
      res = "FALLEN!"; cls = "hit"; sub = `${D.label} drops to 0 HP (${e.dmg} dmg)`;
      boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => fxFlash(e.d.x, e.d.y, "#e0483f"), T(200)); };
    } else if (!e.dmg) {
      res = "NO DAMAGE"; cls = "blocked"; sub = `${D.label} takes no damage`;
      boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => { fxFlash(e.d.x, e.d.y, "#5fbf73"); fxFloat(e.d.x, e.d.y, "0 DMG", "#8fe0a0"); }, T(220)); };
    } else {
      res = e.crit ? `CRITICAL! -${e.dmg} HP` : `-${e.dmg} HP`; cls = "hit"; sub = `${D.label} has ${e.left} HP left`;
      const tag = e.crit ? `CRIT -${e.dmg}` : `-${e.dmg}`;
      boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => { fxFlash(e.d.x, e.d.y, e.crit ? "#ffcf5a" : "#e0483f"); fxFloat(e.d.x, e.d.y, tag, e.crit ? "#ffe07d" : "#ff7a70"); }, T(220)); };
    }
  } else if (e.type === "attack") {
    $("cbAn").textContent = "Attack"; $("cbDn").textContent = (e.def && e.def.length) ? "Defend (black shields block)" : "";
    await tumbleDice(cbA, e.atk || [], "skull", "hit", isSkipped);
    if (e.def && e.def.length) { await fxWait(skipped ? 0 : T(200)); await tumbleDice(cbD, e.def, "black", "blk", isSkipped); }
    if (!e.hits) { res = "MISS"; cls = "miss"; sub = "No skulls"; boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => fxFloat(e.d.x, e.d.y, "MISS", "#d8d2de"), T(220)); }; }
    else if (!e.dmg) { res = "BLOCKED!"; cls = "blocked"; sub = `${D.label} blocks every hit`; boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => { fxFlash(e.d.x, e.d.y, "#5fbf73"); fxFloat(e.d.x, e.d.y, "BLOCKED", "#8fe0a0"); }, T(220)); }; }
    else if (e.kill) { res = "DESTROYED!"; cls = "kill"; sub = `${A.label} slays ${who(e.d, D)}`; boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => { fxFlash(e.d.x, e.d.y, "#ffcf5a"); fxBurst(e.d); }, T(200)); }; }
    else { res = `${e.dmg} HIT${e.dmg === 1 ? "" : "S"}!`; cls = "hit"; sub = `${D.label} has ${e.left} Body left`; boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => { fxFlash(e.d.x, e.d.y, "#e0483f"); fxFloat(e.d.x, e.d.y, `-${e.dmg}`, "#ff7a70"); }, T(220)); }; }
  } else if (e.type === "mattack") {
    $("cbAn").textContent = e.resume ? "Incoming" : "Attack";
    cbD.innerHTML = "";
    if (e.resume) { cbA.innerHTML = ""; for (let i = 0; i < (e.hits || 0); i++) { const s = dieSpan("skull"); s.classList.add("landed", "hit"); cbA.appendChild(s); } await fxWait(T(300)); }
    else await tumbleDice(cbA, e.atk || [], "skull", "hit", isSkipped);
    const n = e.hits ?? (e.atk || []).filter(f => f === "skull").length;
    mHits = n;
    if (!n) { res = "MISS"; cls = "miss"; sub = "No skulls"; boardFx = () => { fxLunge(e.a, e.d); setTimeout(() => fxFloat(e.d.x, e.d.y, "MISS", "#d8d2de"), T(220)); }; }
    else { res = `${n} SKULL${n === 1 ? "" : "S"}!`; cls = "hit"; sub = `${D.label} must defend`; boardFx = e.resume ? () => {} : () => { fxLunge(e.a, e.d); setTimeout(() => fxFlash(e.d.x, e.d.y, "#e0483f"), T(220)); }; }
  } else if (e.type === "defend") {
    $("cbAn").textContent = "Incoming"; $("cbDn").textContent = "Defend (white shields block)";
    cbA.innerHTML = ""; for (let i = 0; i < (e.hits || 0); i++) { const s = dieSpan("skull"); s.classList.add("hit"); cbA.appendChild(s); }
    await fxWait(skipped ? 0 : T(250));
    await tumbleDice(cbD, e.def || [], "white", "blk", isSkipped);
    if (e.fell) { res = "FALLEN!"; cls = "hit"; sub = `${D.label} drops to 0 Body`; boardFx = () => { fxFlash(e.d.x, e.d.y, "#e0483f"); }; }
    else if (!e.dmg) { res = "BLOCKED!"; cls = "blocked"; sub = `${D.label} takes no damage`; boardFx = () => { fxFlash(e.d.x, e.d.y, "#5fbf73"); fxFloat(e.d.x, e.d.y, "BLOCKED", "#8fe0a0"); }; }
    else { res = `-${e.dmg} BODY`; cls = "hit"; sub = `${D.label} has ${e.left} Body left`; boardFx = () => { fxFlash(e.d.x, e.d.y, "#e0483f"); fxFloat(e.d.x, e.d.y, `-${e.dmg}`, "#ff7a70"); }; }
  } else { box.classList.remove("show"); return; }
  R.textContent = res; R.className = "res " + cls + " slam"; Sb.textContent = sub; Sb.classList.add("on");
  try { boardFx(); } catch (err) {}
  if (e.staggered && e.d) setTimeout(() => fxFloat(e.d.x, e.d.y, "STAGGERED!", "#f0cf78"), T(520));
  if (e.triggers && e.triggers.length && e.a) {
    e.triggers.forEach((tr, i) => {
      setTimeout(() => {
        fxFloat(e.a.x, e.a.y, tr.name, "#ffcf5a");
        toast(tr.name, tr.sub || "");
      }, T(460 + i * 320));
    });
  }
  if ((e.type === "defend" || (e.type === "mattack" && e.d20 != null)) && e.d) releaseHero(e.d.id);
  if (e.kill || e.fell || e.crit || (e.type !== "mattack" && e.dmg >= 2) || (e.d20 != null && e.dmg >= 4)) setTimeout(() => fx3d.shake(e.kill || e.fell || e.crit ? 1.5 : 1), T(220));
  if (!e.resume) say(combatLine(e.type, e, e.type === "mattack" && e.d20 == null ? mHits : e, `${e.fxId}:${e.pid || ""}:${e.type}`));
  if (e.type === "mattack" && e.d20 == null && e.pid && mHits > 0 && (S.pending || []).some(p => p.id === e.pid)) {
    // Hold the panel open until this hero rolls Defend, here or in the sidebar.
    const hh = S.heroes[e.d.id] || (S.allies || {})[e.d.id];
    box.querySelector(".skip").textContent = "";
    // The count comes from the server (S.options.defendDice): potions, pits and Quest 10's gold change it.
    const nd = ((S.options || {}).defendDice || {})[e.pid] ?? (hh ? hh.defend : 2);
    cbD.innerHTML = `<button class="primary cbbtn" type="button">${esc(D.label)}: ${nd ? `roll ${nd} Defend dice` : "no Defend dice: take the blow"}</button>`;
    const btn = cbD.querySelector("button");
    btn.addEventListener("click", ev => { ev.stopPropagation(); btn.disabled = true; defend(e.pid); });
    fxUnplayed.delete(e.pid); renderSide();
    const dEv = await waitDefense(e.pid);
    if (dEv) {
      skipped = false; box.querySelector(".skip").textContent = "click to skip";
      $("cbDn").textContent = "Defend (white shields block)";
      R.className = "res"; Sb.classList.remove("on");
      await tumbleDice(cbD, dEv.def || [], "white", "blk", isSkipped);
      let bfx = () => {};
      if (dEv.fell) { res = "FALLEN!"; cls = "hit"; sub = `${D.label} drops to 0 Body`; bfx = () => fxFlash(e.d.x, e.d.y, "#e0483f"); }
      else if (!dEv.dmg) { res = "BLOCKED!"; cls = "blocked"; sub = `${D.label} takes no damage`; bfx = () => { fxFlash(e.d.x, e.d.y, "#5fbf73"); fxFloat(e.d.x, e.d.y, "BLOCKED", "#8fe0a0"); }; }
      else { res = `-${dEv.dmg} BODY`; cls = "hit"; sub = `${D.label} has ${dEv.left} Body left`; bfx = () => { fxFlash(e.d.x, e.d.y, "#e0483f"); fxFloat(e.d.x, e.d.y, `-${dEv.dmg}`, "#ff7a70"); }; }
      R.textContent = res; void R.offsetWidth; R.className = "res " + cls + " slam"; Sb.textContent = sub; Sb.classList.add("on");
      try { bfx(); } catch (err) {}
      releaseHero(e.d.id);
      if (dEv.fell || dEv.dmg >= 2) fx3d.shake(dEv.fell ? 1.5 : 1);
      say(combatLine("defend", e, dEv, `${dEv.fxId || e.fxId}:${e.pid}:defend`));
      await fxWait(skipped ? 350 : T(1500));
    }
    box.classList.remove("show"); await fxWait(180);
    return;
  }
  await fxWait(skipped ? 350 : T(1500));
  clearDiceThrow();
  box.classList.remove("show"); await fxWait(180);
}
let toastTimer = null, toastQ = [], toastBusy = false;
function toast(big, small, kind) { toastQ.push([big, small, kind || ""]); if (!toastBusy) nextToast(); }
function nextToast() {
  const t = $("toast"); const item = toastQ.shift();
  if (!item) { toastBusy = false; return; }
  toastBusy = true; const [big, small, kind] = item;
  t.querySelector(".big").textContent = big; t.querySelector(".small").textContent = small;
  t.classList.remove("fall", "rise"); if (kind) t.classList.add(kind);
  t.classList.add("show"); clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.classList.remove("show"); setTimeout(nextToast, 380); }, T(kind ? 3600 : 3200));
}
// Fall / rise effects: detected by comparing each hero's alive flag between renders. A hero who leaves by the
// stairs in an escape quest (escaped, hqgm.rules.ending) is not alive either: that is an "escape", not a fall.
let prevAlive = null; const heroFx = {};
const FX_MS = T(1300);
function heroFxActive(id, type) {
  const f = heroFx[id]; if (!f || f.type !== type) return 0;
  const dt = performance.now() - f.t; return dt < FX_MS ? Math.max(1, Math.round(dt)) : 0;
}
function checkHeroFx() {
  const now = {}; for (const id of Object.keys(S.heroes || {})) now[id] = !!shownHero(id).alive;   // held: not fallen yet
  const events = [];
  if (prevAlive) for (const id of Object.keys(now)) {
    if (prevAlive[id] === true && now[id] === false && S.heroes[id].escaped) events.push(["escape", id]);
    else if (prevAlive[id] === true && now[id] === false) { heroFx[id] = { type: "fall", t: performance.now() }; events.push(["fall", id]); }
    else if (prevAlive[id] === false && now[id] === true) { heroFx[id] = { type: "rise", t: performance.now() }; events.push(["rise", id]); }
  }
  prevAlive = now;
  if (events.length) setTimeout(() => { if (S) renderBoard(); }, FX_MS + 50);
  return events;
}

export { checkFx, checkHeroFx, defWaiter, held, dieSpan, FX_MS, fxBurst, fxBusy, fxFlash, fxFloat, fxLunge, fxQ, fxSkip, fxSvg, fxUnplayed, fxWait, fxWho, heroFxActive, lastFxId, lungeOf, maybeResume, nextFx, nextToast, overlayUp, pendingReady, playFx, prevAlive, resumedPids, showAttack, toast, toastBusy, toastQ, toastTimer, tumbleDice, waitDefense, waitOverlays, waitPending };
