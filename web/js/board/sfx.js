// board/sfx.js: Sound effects (issue #59): dice, footsteps, blows, blocks, deaths, doors and traps.
//
// What it owns: loading the clips in web/sounds/ (made by scripts/make_sfx.py; any one can be replaced by a
// recorded CC0 sound of the same name), playing them through Web Audio, the Effects button next to the voice
// button (it steps Off, Low, Medium, High; remembered per browser), and noticing the few things that only show
// up as a change in game/state (a hero's step, a door opening). It does not decide when a blow lands: the battle
// panel (fx.js) and the trap scroll (cards.js) call sfx() at the moments they already show.
//
// Nothing here is a rule and nothing is sent anywhere. A clip that fails to load is silent. Browsers only start
// sound after the player has clicked or pressed a key on the page, so the first sounds of a fresh page wait for
// that (the AudioContext is resumed on the first gesture).
import { $, S, shownState } from "./core.js";

const NAMES = ["dice", "swing", "hit", "block", "slay", "fall", "step1", "step2", "step3", "door", "shot", "trap"];
const LEVELS = [0, 0.25, 0.5, 1];                     // Off, Low, Medium, High
const LEVEL_NAMES = ["off", "low", "medium", "high"];
const KEY = "bs.sfx";

let level = 2;                                        // Medium until the player picks
try { const v = Number(localStorage.getItem(KEY)); if (LEVELS[v] !== undefined && localStorage.getItem(KEY) !== null) level = v; } catch (e) {}

let ac = null, master = null;
const buffers = {};                                   // name -> Promise<AudioBuffer | null>
function context() {
  if (ac) return ac;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  ac = new AC();
  master = ac.createGain();
  master.gain.value = LEVELS[level];
  master.connect(ac.destination);
  return ac;
}
function load(name) {
  if (!buffers[name]) {
    const a = context();
    buffers[name] = !a ? Promise.resolve(null) : fetch(`sounds/${name}.ogg`)
      .then(r => { if (!r.ok) throw new Error(`${name} ${r.status}`); return r.arrayBuffer(); })
      .then(b => a.decodeAudioData(b))
      .catch(() => null);                             // missing or unplayable: that sound stays silent
  }
  return buffers[name];
}
// The first click or key press on the page lets sound start; fetch the clips then, so the first blow is ready.
function unlock() {
  const a = context();
  if (!a) return;
  const done = () => {
    if (a.state === "running") {
      for (const ev of ["pointerdown", "keydown"]) document.removeEventListener(ev, unlock, { capture: true });
    }
  };
  if (a.state === "suspended") a.resume().then(done).catch(() => {});
  else done();
  if (level) NAMES.forEach(load);
}
for (const ev of ["pointerdown", "keydown"]) document.addEventListener(ev, unlock, { capture: true, passive: true });

const lastAt = {};                                     // name -> when it last started (no machine-gun repeats)
// Play a sound. opts: gain (0..1, on top of the volume), rate (playback speed; a little random by default so a
// repeated sound is not identical), delay (ms), gap (ms: skip if the same sound started more recently than this).
function sfx(name, opts = {}) {
  if (!level || !NAMES.includes(name)) return;
  const a = context();
  if (!a || a.state !== "running") return;          // no gesture yet: stay quiet rather than queue a burst
  const now = performance.now();
  if (opts.gap && lastAt[name] && now - lastAt[name] < opts.gap) return;
  lastAt[name] = now;
  load(name).then(buf => {
    if (!buf || !level) return;
    const src = a.createBufferSource(), g = a.createGain();
    src.buffer = buf;
    src.playbackRate.value = opts.rate ?? (0.94 + Math.random() * 0.12);
    g.gain.value = opts.gain ?? 1;
    src.connect(g).connect(master);
    src.start(a.currentTime + (opts.delay || 0) / 1000);
  });
}
// A run of footsteps: n steps, `every` ms apart (a monster walking its route on Zargon's turn).
function steps(n, every, gain = 0.7) {
  for (let i = 0; i < Math.min(n, 12); i++) sfx("step" + (1 + (i % 3)), { delay: i * every, gain });
}

// ---------- Changes in game/state that make a sound ----------
// A hero or companion (ally) who moved one square since the last update took a step (the board walks a path a
// square at a time); a door that is open now and was not before creaked open. The first state seen makes no sound.
let seen = null;
function checkSfx() {
  if (!S) return;
  const now = { heroes: {}, allies: {}, doors: {} };
  for (const [id, h] of Object.entries(S.heroes || {})) now.heroes[id] = [h.x, h.y];
  for (const [id, a] of Object.entries(S.allies || {})) now.allies[id] = [a.x, a.y];
  for (const [k, v] of Object.entries(shownState().doors || {})) now.doors[k] = v;
  if (seen) {
    for (const [id, [x, y]] of Object.entries(now.heroes)) {
      const p = seen.heroes[id];
      if (p && Math.max(Math.abs(p[0] - x), Math.abs(p[1] - y)) === 1) sfx("step" + (1 + Math.floor(Math.random() * 3)), { gain: 0.75, gap: 60 });
    }
    for (const [id, [x, y]] of Object.entries(now.allies)) {
      const p = (seen.allies || {})[id];
      if (p && Math.max(Math.abs(p[0] - x), Math.abs(p[1] - y)) === 1) sfx("step" + (1 + Math.floor(Math.random() * 3)), { gain: 0.75, gap: 60 });
    }
    if (Object.entries(now.doors).some(([k, v]) => v === "open" && seen.doors[k] !== "open")) sfx("door", { gap: 400 });
  }
  seen = now;
}

// ---------- The Effects button ----------
function setSfxBtn() {
  const b = $("sfxBtn");
  if (!b) return;
  const on = level > 0;
  b.classList.toggle("on", on);
  b.dataset.level = LEVEL_NAMES[level];
  b.setAttribute("aria-label", `Sound effects ${LEVEL_NAMES[level]}`);
  b.title = `Sound effects: ${LEVEL_NAMES[level]}. Click for ${LEVEL_NAMES[(level + 1) % LEVELS.length]}`;
}
const sfxBtn = $("sfxBtn");
// Set the level (0 Off to 3 High): the die button cycles it, the Settings screen (issue #70) picks one.
function setSfxLevel(n) {
  if (LEVELS[n] === undefined) return;
  level = n;
  try { localStorage.setItem(KEY, String(level)); } catch (e) {}
  unlock();
  if (master) master.gain.value = LEVELS[level];
  setSfxBtn();
  if (level) sfx("dice", { gain: 0.8, rate: 1 });   // a sample at the new volume
}
if (sfxBtn) sfxBtn.addEventListener("click", () => setSfxLevel((level + 1) % LEVELS.length));
setSfxBtn();
const sfxLevel = () => level;

export { checkSfx, LEVEL_NAMES as SFX_LEVELS, setSfxLevel, sfx, sfxLevel, steps };
