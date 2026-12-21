// board/view3d.js: the 2D / 3D switch over the map (phase 2 of the 3D board, issue #23). In 3D the map is drawn
// by the 3D view (js/board3d/board3d.js) instead of the SVG board; the side panel, dice, cards, scrolls and
// pop-ups stay as they are. The choice and the 3D camera are remembered per browser (localStorage).
//
// Playing from 3D (phase 3, issue #24): the 3D view draws what S.options offers and reports clicks (onPick); this
// module answers them with the same calls the 2D board makes (moveHero, moveAlly, the jump intent, openDoor,
// selecting a monster for the side panel's attack buttons). No rules here either.
//
// three.js and the models (about 130 MB) are loaded only when 3D is on screen (a dynamic import), so a 2D board
// starts as fast as before.
//
// Phase 8 (issue #29): 3D is the default view where the browser has WebGL 2 (2D when it does not, or when the 3D
// view fails to start). The 3D options (graphics, walls, camera speed, torchlight, textures, follow) are remembered
// per browser with the 2D / 3D choice and the camera. Both are chosen on the Settings screen (board/settings.js,
// Menu > Settings); the game screen keeps only the camera buttons (orbit, Focus), which are play, not settings.
import { armoryOpen, renderArmory } from "./armory.js";
import { $, HERO_META, requestRender, S, send, setStatus, shownState, T, TOPT, ui } from "./core.js";
import { held, toast } from "./fx.js";
import { pickSpellTarget } from "./spells.js";
import { moveAlly, moveHero, openDoor } from "./turn.js";

const MODE_KEY = "bs.boardView", CAMERA_KEY = "bs.camera3d", SETTINGS_KEY = "bs.settings3d";
const OLD_GFX_KEY = "bs.graphics3d";      // before phase 8 the graphics choice was saved on its own
const DEFAULTS = { gfx: "full", walls: "cut", camSpeed: 1, torches: true, tex: "painted", follow: true };
const store = {
  get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },      // private mode: nothing kept
  set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
};
function loadSettings() {
  let saved = {};
  try { saved = JSON.parse(store.get(SETTINGS_KEY) || "{}") || {}; } catch (e) { saved = {}; }
  if (!saved.gfx && store.get(OLD_GFX_KEY) === "light") saved.gfx = "light";
  const out = { ...DEFAULTS };
  if (saved.gfx === "light") out.gfx = "light";
  if (["cut", "full", "low"].includes(saved.walls)) out.walls = saved.walls;
  if ([0.6, 1, 1.6].includes(Number(saved.camSpeed))) out.camSpeed = Number(saved.camSpeed);
  if (saved.torches === false) out.torches = false;
  if (saved.tex === "drawn") out.tex = "drawn";
  if (saved.follow === false) out.follow = false;
  return out;
}
const settings = loadSettings();
const hasWebGL2 = (() => { try { return !!document.createElement("canvas").getContext("webgl2"); } catch (e) { return false; } })();
let view = null, loading = null;
// The title screen's 3D looks cover the whole window (title/backdrop.js): while one is up the board's own 3D view
// stops drawing, so the two scenes never render at once.
let covered = false;
let mode = hasWebGL2 && store.get(MODE_KEY) !== "2d" ? "3d" : "2d";

function load() {
  if (!loading) {
    loading = import("../board3d/board3d.js").then(m => {
      m.init({ container: $("view3dBox"), cameraKey: CAMERA_KEY, onStatus: setStatus, onPick: picked, pace: T,
               graphics: settings.gfx });
      for (const k of ["walls", "torches", "camSpeed", "tex", "follow"]) if (settings[k] !== DEFAULTS[k]) m.setOption(k, settings[k]);
      view = m;
      window.b3d = m.debug;               // for the console and tests/test_ui_smoke.py
      if (S) m.update(shownState(), context());
      takePortraits();
      m.setRunning(mode === "3d" && !covered);
      return m;
    }).catch(err => {
      // No 3D on this computer after all (the WebGL context was refused, a file failed): back to the flat board,
      // for this visit only, so a passing problem does not turn 3D off for good.
      view = null; loading = null;
      const why = String(err.message || err);
      toast("The 3D view could not start", "Showing the 2D board. " + why + " To try again: Menu, Settings, View 3D.");
      setMode("2d", false);
    });
  }
  return loading;
}

// The HUD's rail (issue #57) shows each hero, and Zargon, as a picture of their 3D model: photographed once each
// model has loaded (board3d/portraits.js portrait()), kept in ui.portraits, and drawn by the next render. No model, no
// picture: the card keeps its letter (or Zargon's hooded shape).
// Asked for from render3d, because the hero list (the roster) may arrive after the 3D view has loaded.
const asked = new Set();
function takePortraits() {
  if (!view) return;
  for (const id of [...Object.keys(HERO_META), "zargon", ...Object.keys((S && S.allies) || {})]) {   // allies: Sir Ragnar
    if (asked.has(id)) continue;
    asked.add(id);
    view.portrait(id).then(url => { if (url) { ui.portraits[id] = url; if (S) requestRender(); if (armoryOpen) renderArmory(); } }).catch(() => {});
  }
}

function setMode(m, remember = true) {
  mode = m;
  if (remember) store.set(MODE_KEY, m);
  const is3d = m === "3d";
  document.body.classList.toggle("is3d", is3d);
  $("view3dBox").hidden = !is3d;
  if (is3d) load();
  if (view) { view.setRunning(is3d && !covered); if (is3d && S) view.update(shownState(), context()); }
  if (S) requestRender();                 // the sidebar or the HUD: the action bar and rail draw a little differently
}

// What the 3D view may offer now: the same test as the 2D board's highlights (the heroes' phase, a turn in
// progress, nothing moving), and the monster selected for the attack buttons.
const context = () => ({ interactive: !!(S && S.phase === "heroes" && S.turn && !ui.busy), selected: ui.selected, spellTarget: ui.spellTarget, held });

// Called by render() with every new game/state; only the 3D view on screen is kept up to date.
function render3d() { if (view && mode === "3d" && S) { view.update(shownState(), context()); takePortraits(); } }

// The board effects of js/board/fx.js, played in 3D too when 3D is on screen (phase 5, issue #26). move resolves
// when the monster has walked its route, so fx.js plays Zargon's turn one monster at a time.
const on3d = () => !!view && mode === "3d";
const fx3d = {
  aim: (a, d) => { if (on3d()) view.fx.aim(a, d); },
  lunge: (a, d) => { if (on3d()) view.fx.lunge(a, d); },
  shot: (a, d) => { if (on3d()) view.fx.shot(a, d); },
  flash: (x, y, c) => { if (on3d()) view.fx.flash(x, y, c); },
  shake: p => { if (on3d()) view.fx.shake(p); },
  float: (x, y, t, c) => { if (on3d()) view.fx.float(x, y, t, c); },
  burst: w => { if (on3d()) { view.fx.burst(w); render3d(); } },
  // A spell's fire, light or wind, {fx, from, at, dread: a monster cast it}; a bolt's path, how long a
  // room burns on (hold, ms); the squares of a summoning; who escapes (id); which
  // way the Genie's door runs (door: V or H) (fx.js playSpell); resolves when it reaches the target.
  spell: r => {
    const ms = on3d() ? view.fx.spell(r) : 0;
    return ms ? new Promise(res => setTimeout(res, ms)) : Promise.resolve();
  },
  // A summoned monster climbs out of the floor; call it just before the monster is drawn for the first time.
  rise: w => { if (on3d()) view.fx.rise(w); },
  // The Genie strikes whoever or whatever he came for, and is gone.
  strike: () => { if (on3d()) view.fx.strike(); },
  // Glide the camera to board square (x, y) if it is off to one side; resolves when it gets there.
  look: (x, y) => {
    if (!on3d()) return Promise.resolve();
    const ms = view.fx.watch(x + .5, y + .5);
    return ms ? new Promise(res => setTimeout(res, ms + 40)) : Promise.resolve();
  },
  move: e => {
    if (!on3d()) return Promise.resolve();
    const ms = view.fx.move(e);
    render3d();                           // drawn at its new square now, walking there
    return new Promise(res => setTimeout(res, ms + 60));
  },
};

// A click in the 3D view: run what the 2D board runs for the same click. The server checks every intent.
function picked(p) {
  if (p.kind === "monster") {
    if (ui.spellTarget && ui.spellTarget.targetKind === "monster") { pickSpellTarget(p.id, "monster"); return; }
    ui.selected = ui.selected === p.id ? null : p.id; requestRender(); return;
  }
  if (p.kind === "hero") {
    if (ui.spellTarget && ui.spellTarget.targetKind === "hero") { pickSpellTarget(p.id, "hero"); return; }
    return;
  }
  if (ui.busy) return;
  if (p.kind === "move") moveHero(p.key);
  else if (p.kind === "door") openDoor(p.key);
  else if (p.kind === "jump") send("jump", { hero: S.active, trap: p.trap, to: p.to });
  else if (p.kind === "ally") {
    const to = TOPT(), a = to && to.ally && (S.allies || {})[to.ally.id];
    if (a) moveAlly(a, p.key);
  }
}

// Q / E orbit, F centers on the active hero, R turns them, + / - zoom (only in 3D, not while a pop-up is open).
document.addEventListener("keydown", e => {
  if (mode !== "3d" || !view || e.ctrlKey || e.altKey || e.metaKey) return;
  if (e.target.closest && e.target.closest("input, textarea, select")) return;
  if (document.querySelector(".modal-back:not([hidden]), #qnote:not([hidden]), #cardView:not([hidden]), #title:not([hidden])")) return;
  const k = e.key.toLowerCase();
  if (k === "q") view.orbitBy(-Math.PI / 4);
  else if (k === "e") view.orbitBy(Math.PI / 4);
  else if (k === "f") view.focus();
  else if (k === "r") view.turnActive();
  else if (k === "+" || k === "=") view.zoomBy(0.8);
  else if (k === "-" || k === "_") view.zoomBy(1.25);
});

$("orbitL").addEventListener("click", () => view && view.orbitBy(-Math.PI / 4));
$("orbitR").addEventListener("click", () => view && view.orbitBy(Math.PI / 4));
$("focus3d").addEventListener("click", () => view && view.focus());
// ---------- The 3D options (set from the Settings screen, board/settings.js) ----------
// Graphics: full or light (light: fewer pixels, smaller shadows, only the nearest torches). Walls: cutaway, full
// height or low. Camera speed: drag and wheel. Torchlight: the flickering lights (off: the fill light only).
// Follow: the camera glides to the hero whose turn it is and keeps them in view as they walk (issue #59).
// Textures: the painted floor and wall pictures, or the simple drawn ones.
function saveSetting(key, value) {
  settings[key] = value;
  store.set(SETTINGS_KEY, JSON.stringify(settings));
  if (!view) return;
  if (key === "gfx") view.setGraphics(value); else view.setOption(key, value);
}

setMode(mode, false);

// For the Settings screen (board/settings.js, issue #70): the view and the 3D options, read and set here so they
// are stored where they always were.
const viewMode = () => mode;
const settings3d = () => ({ ...settings });

// The title screen's 3D look is up (on) or gone: pause or resume the board's 3D view.
function coverBoard(on) {
  covered = on;
  if (view) view.setRunning(mode === "3d" && !on);
}

// What the 3D view draws with: "webgpu", "webgl", or null while it has not loaded.
const backend3d = () => (view ? view.backend : null);

export { backend3d, coverBoard, fx3d, hasWebGL2, render3d, saveSetting, setMode, settings3d, viewMode };
