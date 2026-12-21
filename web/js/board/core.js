// board/core.js: The fixed board, figure names and colors, the shared state (S, the options), geometry helpers,
// effects chips and talking to the server (adopt, act, send).
// Split out of the single board.js (issue #8); the modules share state through core.js.
// Rendering goes through here too (onRender, requestRender, safeRender; issue #127): core.js imports nothing from
// main.js, so no module does, and the board's modules never load in a cycle with the entry point.
import { H, isWallEdge, K, reg, REGION, ROOMS, W } from "../layout.js";

// ---------- Fixed gameboard (the printed board, same for every quest) ----------
// Its size, rooms and walls (W, H, ROOMS, REGION, reg, isWallEdge, K) are js/layout.js, shared with the 3D view.
const CS = 40, PAD = 0;
const SLOW = 1.1;                       // global animation slow-down (1 = original speed); keep --slow in the CSS in step
const T = ms => Math.round(ms * SLOW);

// Heroes and monster types come from the server (/api/roster, hqgm/roster.py: data/heroes.json and
// data/monsters.json), loaded once at boot before the first render (loadRoster).
// HERO_META[id] = {label, type, init, color, role, spellSchools, abilities}; MON_META[type] = [name, abbr].
// Hero names (issue #98): ``type`` is the character card's name ("Dwarf"); ``label`` reads the name the players
// gave the hero in this game (S.heroes[id].name, "Borin") and falls back to the type, so every place that shows
// a hero shows their name without knowing about names. Where a sentence puts "the" before a hero, use
// theHero(id) ("Borin", "the Dwarf").
const HERO_META = {};
const MON_META = {};
// The card pictures of the open campaign's sets, "<deck>/<slug>-<year>[-n]" (board/cards.js maps names to them).
const CARD_FILES = [];
const spellSchoolsOf = hid => (S && S.heroes && S.heroes[hid] && S.heroes[hid].spellSchools) || (HERO_META[hid] && HERO_META[hid].spellSchools) || [];
const hpOf = fig => fig ? (fig.hp ?? fig.body ?? 0) : 0;
const maxHpOf = fig => fig ? (fig.maxHp ?? fig.maxBody ?? fig.hp ?? fig.body ?? 0) : 0;
async function loadRoster() {
  const r = await (await fetch("/api/roster")).json();
  Object.assign(HERO_META, r.heroes);
  for (const [id, m] of Object.entries(HERO_META)) {
    if ("type" in m) continue;
    m.type = m.label;
    Object.defineProperty(m, "label", { get: () => heroName(id) || m.type, enumerable: true, configurable: true });
  }
  for (const [t, m] of Object.entries(r.monsters)) MON_META[t] = [m.name, m.abbr];
  CARD_FILES.splice(0, CARD_FILES.length, ...(r.cardFiles || []));
}
// Allies (playtest, 28 Nov 2026): figures on the heroes' side that are not heroes, in S.allies. Quest 2's Sir
// Ragnar: his escort (the hero who opened his cell) moves him after their own turn; monsters attack him.
// The token's color and letter come from the quest file with the ally (S.allies[id].color / .init, issue #6).
const allyMeta = a => ({ label: a.name || a.id, color: a.color || "#8a6d1f", init: a.init || (a.name || a.id)[0].toUpperCase() });
const livingAllies = () => Object.values((S && S.allies) || {}).filter(a => a.alive !== false);
const escortedBy = hid => livingAllies().find(a => a.escort === hid);
// Who a pending attack or a battle-panel figure is: a hero, or an ally (same id space in S.pending).
function figMeta(id) {
  if (HERO_META[id]) return HERO_META[id];
  const a = ((S && S.allies) || {})[id];
  return a ? allyMeta(a) : { label: id, color: "#555", init: "?" };
}
// The name the players gave a hero in this game, or null (issue #98).
function heroName(id) {
  const h = S && S.heroes && S.heroes[id];
  return (h && typeof h.name === "string" && h.name.trim()) || null;
}
// A hero in a sentence: "Borin", or "the Dwarf" ("The Dwarf" with cap) for a hero without a name.
const theHero = (id, cap = false) => heroName(id) || `${cap ? "The" : "the"} ${HERO_META[id] ? HERO_META[id].type : id}`;
const theFig = id => HERO_META[id] ? theHero(id) : figMeta(id).label;
const FURN_LABEL = { tomb:"Tomb", chest:"Chest", table:"Table", sorcerers_table:"Sorcerer's table", fireplace:"Fireplace",
  throne:"Throne", rack:"Rack", bookcase:"Bookcase", alchemists_bench:"Alchemist's bench", weapons_rack:"Weapons rack", cupboard:"Cupboard" };

// ---------- State ----------
let S = null;   // S = game/state. The private quest map never reaches the browser (M3).
// selected monster id
// animating a move
const peek = () => location.hash === "#zargon";
const $ = id => document.getElementById(id);
const edgeKey = (d,x,y) => d + ":" + x + ":" + y;  // V:x:y = between (x-1,y)|(x,y); H:x:y = between (x,y-1)/(x,y)

function setStatus(t) { $("status").textContent = t; }
function showMsg(t) { const m = $("msg"); if (!t) { m.hidden = true; return; } m.hidden = false; m.textContent = t; }

// ---------- Geometry helpers ----------
// The public part of the quest map lives in S.board (name, goal, stairs, rock); the server puts it there.
const rockSet = () => new Set((S && S.board && S.board.rock) || []);
// What the players may do right now comes from the server with game/state (S.options, worked out by
// hqgm/rules/options.py from game/state alone, issue #7): reachable squares and paths, attacks per monster and
// weapon, jumps, disarms, doors, spells, usable items. The board only draws it; the intents check the rules.
const OPT = () => (S && S.options) || {};
const TOPT = () => (OPT().turn) || null;                     // the active hero's options, or null
const heroOpt = id => ((OPT().heroes) || {})[id] || { spells: [], abilities: [], items: [] };
// Traps the heroes know about (M7): S.traps = {"x,y": {x, y, kind: pit|spear|block|chest, sprung}}. Hidden
// traps stay on the server and spring when a hero steps on them (hqgm/rules/traps.py).
const knownTraps = () => Object.values((S && S.traps) || {});
const TRAP_NAME = { pit: "pit trap", spear: "spear trap", block: "falling block trap", chest: "trapped chest" };
// Fog of war: what the heroes have explored. A revealed room (S.rooms) or a corridor square a hero has seen
// (S.seenCells, kept by the server for the rest of the quest). Games saved before the fog have no seenCells:
// they show no fog. The #zargon peek view shows everything.
function exploredSet() {
  if (!S || !Array.isArray(S.seenCells) || peek()) return null;
  const out = new Set(S.seenCells), rooms = S.rooms || {};
  for (let y=0; y<H; y++) for (let x=0; x<W; x++) { const r = reg(x,y); if (r && rooms[r]) out.add(K(x,y)); }
  const st = S.board && S.board.stairs;
  if (st) for (const [dx,dy] of [[0,0],[1,0],[0,1],[1,1]]) out.add(K(st.x+dx, st.y+dy));
  return out;
}

// Line of sight and reveals run on the server since M3 (hqgm/rules/geometry.py, hqgm/rules/reveal.py):
// they need the private quest map. The board asks with db.act("step" | "open_door" | "new_game").
// A door key "V:x:y" / "H:x:y" is all the board needs to draw a door and find its two squares.
function parseDoor(key) { const [d, x, y] = key.split(":"); return { key, d, x: +x, y: +y }; }


// ---------- Effects (M6) ----------
// Spells, potions and Dread spells leave effects on figures: S.heroes[id].effects / S.monsters[id].effects,
// each {kind, src, ...}. The server applies them (hqgm/rules/effects.py); the board only shows them.
const hasFx = (fig, kind) => !!(fig && fig.effects && fig.effects.some(e => e.kind === kind));
const FX_LABEL = {
  attackDice: e => `+${e.n} attack`, defendDice: e => `+${e.n} defend`, rockSkin: e => `+${e.n || 2} Armor`, extraAttack: () => "Extra attack",
  courage: e => `+${e.accuracy ?? e.acc ?? 1} Acc / +${e.power ?? 1}d6 Pwr`, powerBonus: e => `+${e.n || 1}d6 Power`,
  defenseBuff: e => { const p = []; const ev = e.evasion ?? e.n; if (ev) p.push(`+${ev} Evasion`); if (e.armor) p.push(`+${e.armor} Armor`); return p.join(" / ") || "+2 Evasion"; },
  evasionPenalty: e => `-${e.n || 2} Evasion`, moveMult: e => `x${e.mult || 2} Move`,
  moveDice: e => `x${e.mult} move`, moveBonus: e => `+${e.n} move`, passThroughRock: () => "Through walls",
  veilOfMist: () => "Veil of Mist", fear: () => "Fear", sleep: () => "Asleep", paralyzed: () => "Paralyzed",
  commanded: () => "Commanded", missTurn: () => "Staggered", dreadlights: () => "Dreadlights", restrained: () => "Vines",
  stone: e => e.turns > 0 ? `Stone (${e.turns} turn${e.turns === 1 ? "" : "s"})` : "Stone (wakes next turn)" };
const FX_BAD = new Set(["fear", "sleep", "paralyzed", "commanded", "missTurn", "dreadlights", "restrained", "stone", "evasionPenalty"]);
function fxChips(fig) {
  const list = (fig && fig.effects) || [];
  if (!list.length) return "";
  return `<div class="fxchips">${list.map(e => `<span class="fxchip${FX_BAD.has(e.kind) ? " bad" : ""}" title="${esc(e.src)}">${esc((FX_LABEL[e.kind] || (() => e.kind))(e))}</span>`).join("")}</div>`;
}

// ---------- Talking to the server ----------
// Since M4 the board never changes game/state itself: every button sends an intent (db.act) and the
// server applies the rules (hqgm/rules/), rolls the dice (hqgm/dice.py) and answers with the new state.
// The same state is pushed to every other open tab. Sver is the store version of S, so an older copy
// (a push that arrives after a newer reply) never replaces a newer one.
let acting = Promise.resolve();       // intents go one at a time, in click order
function adopt(data, version) {
  if (!data || version < ui.Sver) return false;
  S = JSON.parse(JSON.stringify(data)); ui.Sver = version;
  if (ui.selected && !(S.monsters||{})[ui.selected]) ui.selected = null;
  setStatus(`Synced · rev ${S.rev||0}`);
  return true;
}
// Resolves to true when the server applied the intent (S is then the new state), false when the rules
// said no, the server failed or the connection dropped (the reason shows in the footer).
let lastActError = "";
function act(action, args) {
  const p = acting.then(() => ui.db.act(action, args)).then(res => { adopt(res.data, res.version); lastActError = ""; return true; }, e => {
    lastActError = e && e.code === "illegal" ? e.message : "Server error: " + (e && (e.message || e.code) || e);
    setStatus(lastActError);
    return false;
  });
  acting = p.then(() => {}, () => {});
  return p;
}
async function send(action, args) { const ok = await act(action, args); requestRender(); return ok; }

// ---------- Rendering (issue #127) ----------
// main.js registers its render() with onRender at load; every other module asks for a redraw here, never by
// importing main.js (that made a cycle: core, view and view3d imported main.js, which imports them) and never
// through window.render (kept on window for the browser tests only). Before main.js registers, asking draws
// nothing, as the old "if (window.render)" guards did.
const renderers = [];
function onRender(fn) { renderers.push(fn); }
// Redraw now, but never let a drawing error end what is going on (issue #121). render() reads the whole state, so
// a state the board does not expect yet (a new effect, an old save) can make it throw; the game on the server is
// fine, so say so in the footer and go on. For a walk, which draws every step as it goes.
function safeRender() {
  try { for (const fn of renderers) fn(); }
  catch (e) {
    console.error(e);
    setStatus(`Display error: ${(e && e.message) || e} (the game is fine; reload the page if it stays)`);
  }
}
// Redraw soon: once, in a microtask, however many ask before it runs, so an action's reply and the copy of the same
// state the server pushes draw once. Still before the browser paints, so nothing shows the old board.
let renderQueued = false;
function requestRender() {
  if (renderQueued) return;
  renderQueued = true;
  queueMicrotask(() => { renderQueued = false; safeRender(); });
}
// Run fn with the board busy (clicks ignored, buttons greyed), and always free it again and redraw, even when fn
// throws (issue #121: a throw left ui.busy set for good and the board ignored every click). Resolves to what fn
// resolves to, or false when the board was busy already and fn did not run.
async function busyWhile(fn) {
  if (ui.busy) return false;
  ui.busy = true;
  try { return await fn(); }
  finally { ui.busy = false; safeRender(); }
}


function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" })[c]); }

// State more than one module changes (a module cannot assign another module's exported let).
export const ui = {
  Sver: 0,
  busy: false,
  campaignDoc: null,
  db: null,
  lastPhase: null,
  lastRound: null,
  portraits: {},     // hero id or "zargon" -> a picture of its 3D model (view3d.js), for the HUD's rail
  phones: { heroes: {}, phones: 0 },   // who plays from a phone (table/phones, board/phones.js; issue #106)
  resetArmed: false,
  selected: null,
  spellTarget: null,   // { caster, spell, desc, msg } when picking a monster target directly on the board
  title: true,         // the title screen is up (board/title.js): the board draws behind it, but nothing pops up
  // Heroes drawn as they were until the battle panel shows what happened to them (Dave, 12 Dec 2026: the portrait
  // lost its Body while the Defend dice still rolled). id -> {body, alive}. fx.js holds and releases them; the
  // board reads heroes through shownHero / shownState, never S.heroes, wherever it draws them.
  heldHeroes: {},
  // The same for a spell whose fire or light has not landed yet (Dave, 15 Dec 2026: the result showed while the fire
  // was still flying). heldMonsters: id -> the target as it last stood (a slain one is gone from S). heldLog: the "casts" lines whose
  // result is not shown yet. heldDice: the dice tray keeps the last roll until the resist dice have been thrown.
  heldMonsters: {},
  heldLog: [],
  // The whole map as it was (the last state before a Genie opened a door), until he has struck it: the 3D board only.
  heldBoard: null,
  heldDice: false
};

// A hero as the board should draw them now: the server's state, with what a battle animation still holds back.
function shownHero(id) {
  const h = S && S.heroes[id], o = ui.heldHeroes[id];
  return h && o ? { ...h, ...o } : h;
}
// The monsters as the board should draw them now, by id (the same idea, for a spell's target).
// One held as null is not there yet (its summoning smoke has not risen) or no longer (it has just escaped).
function shownMonsters() {
  return Object.fromEntries(Object.entries({ ...((ui.heldBoard || S || {}).monsters), ...ui.heldMonsters }).filter(([, m]) => m));
}
// The log as the board should show it now: up to the first cast whose result is still to come.
function shownLog() {
  const log = (S && S.log) || [];
  let end = log.length;
  for (const line of ui.heldLog) {
    const at = log.map(e => e.m).lastIndexOf(line);
    if (at >= 0) end = Math.min(end, at + 1);
  }
  return log.slice(0, end);
}
// What of game/state shows the map (board3d.js dungeonKey draws the dungeon from these).
const MAP_KEYS = ["board", "seenCells", "rooms", "doors", "secretFound", "furniture", "traps", "looseCeiling", "blocked", "mine"];
// The state the 3D view draws: S, with the held figures put back as they were (the same object when nothing is held).
function shownState() {
  if (!S || !(ui.heldBoard || Object.keys(ui.heldHeroes).length || Object.keys(ui.heldMonsters).length)) return S;
  const heroes = { ...S.heroes };
  for (const id of Object.keys(ui.heldHeroes)) if (heroes[id]) heroes[id] = shownHero(id);
  const map = ui.heldBoard ? { options: null, ...Object.fromEntries(MAP_KEYS.map(k => [k, ui.heldBoard[k]])) } : {};
  return { ...S, ...map, heroes, monsters: shownMonsters() };
}

export { $, act, acting, adopt, allyMeta, busyWhile, CARD_FILES, CS, edgeKey, esc, escortedBy, exploredSet, figMeta, FURN_LABEL, FX_BAD, FX_LABEL, fxChips, H, hasFx, HERO_META, heroName, heroOpt, hpOf, isWallEdge, K, knownTraps, lastActError, livingAllies, loadRoster, maxHpOf, MON_META, onRender, OPT, PAD, parseDoor, peek, reg, REGION, requestRender, rockSet, ROOMS, S, safeRender, send, setStatus, showMsg, shownHero, shownLog, shownMonsters, shownState, SLOW, spellSchoolsOf, T, theFig, theHero, TOPT, TRAP_NAME, W };
