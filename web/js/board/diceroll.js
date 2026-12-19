// board/diceroll.js: the red dice thrown across the middle of the screen when the server rolls them (a hero's
// movement, an ally's, a resist roll, Quest 13's loose ceiling). Plain CSS 3D cubes animated with the Web
// Animations API: they fly in from the lower left, tumble, bounce and land showing the numbers the server rolled,
// then the total pops up. The board never rolls anything itself: it only shows game/state.dice.red.
//
// What it owns: the #diceThrow overlay (made on first use) and its sounds. What it does not own: the dice tray
// in the corner (view.js renderDice, which calls throwDice for a new red roll) or the combat dice (fx.js).
// The overlay ignores the pointer (pointer-events: none), so nothing under it stops working while it plays.
import { T } from "./core.js";
import { sfx } from "./sfx.js";

const reduceMotion = () => { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) { return false; } };

// Pips for each face on a 3 x 3 grid (cells 0..8, row by row).
const PIPS = { 1: [4], 2: [2, 6], 3: [2, 4, 6], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8] };
// Where each value sits on the cube, and the turn (rotateX, rotateY in degrees) that brings it to the front.
// Opposite faces add up to 7, as on a real die.
const FACE_AT = { 1: "front", 6: "back", 3: "right", 4: "left", 2: "top", 5: "bottom" };
const SHOW = { 1: [0, 0], 6: [0, 180], 3: [0, -90], 4: [0, 90], 2: [-90, 0], 5: [90, 0] };

let box = null;
let hideTimer = 0;
let fading = null;                  // the overlay's fade-out, cancelled by a new throw

function overlay() {
  if (box) return box;
  box = document.createElement("div");
  box.id = "diceThrow";
  box.className = "dthrow";
  box.setAttribute("aria-hidden", "true");
  box.innerHTML = `<div class="dstage"><div class="dtable"></div><div class="dtotal"><span class="n"></span></div></div>`;
  document.body.appendChild(box);
  return box;
}

function cube(value) {
  const c = document.createElement("div");
  c.className = "dcube";
  for (const [v, face] of Object.entries(FACE_AT)) {
    const f = document.createElement("div");
    f.className = "dface " + face;
    for (let i = 0; i < 9; i++) {
      const p = document.createElement("i");
      if (PIPS[v].includes(i)) p.className = "pip";
      f.appendChild(p);
    }
    c.appendChild(f);
  }
  c.dataset.value = value;
  return c;
}

// Where the throw lands: if ``avoid`` (e.g., the open combat panel #cbx) is visible on screen, place the 3D dice
// cleanly in the open half away from it so both stay completely readable. Otherwise in 3D just under the turn banner
// (.hud-top), else centered on screen.
function place(stage, avoid) {
  if (avoid && !avoid.hidden) {
    const r = avoid.getBoundingClientRect();
    if (r.height > 0) {
      stage.style.left = "50%";
      const vh = window.innerHeight || 800;
      const inTop = (r.top + r.bottom) / 2 < vh / 2;
      if (inTop) {
        stage.style.top = Math.min(vh - 180, Math.round(r.bottom + 36)) + "px";
        stage.style.transform = "translateX(-50%)";
      } else {
        stage.style.top = Math.max(96, Math.round(r.top - 176)) + "px";
        stage.style.transform = "translateX(-50%)";
      }
      return;
    }
  }
  const top = document.body.classList.contains("is3d") && document.querySelector(".hud-top");
  if (!top) { stage.style.left = stage.style.top = stage.style.transform = ""; return; }
  const r = top.getBoundingClientRect();
  stage.style.left = Math.round(r.left + r.width / 2) + "px";
  stage.style.top = Math.round(r.bottom + 28) + "px";
  stage.style.transform = "translateX(-50%)";
}

function clearDiceThrow() {
  clearTimeout(hideTimer);
  if (fading) { fading.cancel(); fading = null; }
  if (box) box.classList.remove("on");
}

// Throw ``values`` (the server's red d6 dice). ``opts.avoid``: DOM element to stay clear of (e.g. #cbx).
// ``opts.holdMs``: how long to stay visible after landing (default 1500 ms). A new throw replaces one still playing.
function throwDice(values, opts = {}) {
  if (!values || !values.length) return 0;
  const o = overlay();
  const table = o.querySelector(".dtable"), total = o.querySelector(".dtotal");
  clearTimeout(hideTimer);
  if (fading) { fading.cancel(); fading = null; }
  table.innerHTML = "";
  total.classList.remove("show");
  const sum = values.reduce((a, b) => a + b, 0);
  total.querySelector(".n").textContent = values.length > 1 ? `${sum} (${values.join("+")})` : String(sum);
  place(o.querySelector(".dstage"), opts.avoid || null);
  o.classList.add("on");
  const still = reduceMotion();
  const fly = T(opts.flyMs || 1050);
  const anims = [];
  values.forEach((v, i) => {
    const slot = document.createElement("div");
    slot.className = "dslot";
    const c = cube(v);
    slot.appendChild(c);
    table.appendChild(slot);
    const [rx, ry] = SHOW[v] || [0, 0];
    const end = `rotateX(${rx}deg) rotateY(${ry}deg)`;
    if (still) { c.style.transform = end; return; }
    // Whole extra turns on the way, different for each die, so they never spin in step.
    const sx = 360 * (2 + i + Math.floor(Math.random() * 2)), sy = 360 * (1 + Math.floor(Math.random() * 2));
    const from = -260 - i * 50, lift = -140 - Math.random() * 60;
    anims.push(slot.animate([
      { transform: `translate(${from}px, 180px)`, opacity: 0 },
      { transform: `translate(${from * .45}px, ${lift}px)`, opacity: 1, offset: .35 },
      { transform: "translate(0, 0)", offset: .7 },                          // first bounce
      { transform: `translate(${12 + i * 6}px, -26px)`, offset: .84 },
      { transform: "translate(0, 0)" },
    ], { duration: fly, easing: "cubic-bezier(.25,.6,.4,1)", fill: "both", delay: i * T(70) }));
    anims.push(c.animate([
      { transform: `rotateX(${rx + sx}deg) rotateY(${ry + sy}deg) rotateZ(${90 + i * 40}deg)` },
      { transform: `rotateX(${rx + sx * .2}deg) rotateY(${ry + sy * .2}deg) rotateZ(${12 - i * 8}deg)`, offset: .7 },
      { transform: `${end} rotateZ(0deg)` },
    ], { duration: fly, easing: "cubic-bezier(.2,.7,.3,1)", fill: "both", delay: i * T(70) }));
  });
  // The throw, then the clatter as they hit the table and settle.
  const landMs = still ? 0 : fly + T(70) * (values.length - 1);
  sfx("swing", { gain: .35, rate: 1.4 });
  sfx("dice", { gain: 1, delay: still ? 0 : fly * .62 });
  setTimeout(() => total.classList.add("show"), still ? 0 : landMs + T(40));
  Promise.all(anims.map(a => a.finished)).then(() => anims.forEach(a => {
    try { a.commitStyles(); a.cancel(); } catch (e) { /* replaced by a newer throw */ }
  }), () => {});
  const holdMs = T(opts.holdMs ?? 1500);
  hideTimer = setTimeout(() => {
    if (still) { o.classList.remove("on"); return; }
    fading = o.animate([{ opacity: 1 }, { opacity: 0 }], { duration: T(650), easing: "ease-in", fill: "forwards" });
    fading.onfinish = () => { o.classList.remove("on"); if (fading) fading.cancel(); fading = null; };
  }, landMs + holdMs);
  return landMs;
}

export { clearDiceThrow, throwDice };
