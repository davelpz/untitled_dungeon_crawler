// title/backdrop.js: the look of the title screen (Dave, 11 Dec 2026: "video games have flashier, more dynamic
// screens"; he chose The Hall, with Zargon's Gaze as a choice in Settings). The menu and its panels stay exactly
// as js/board/title.js builds them; a look only restyles them (a class on #title, CSS in css/title.css) and draws a
// backdrop behind them:
//
//   hall     The Hall (the default): the four heroes in a torchlit hall, Zargon looming behind (3D, title/stage.js)
//   gaze     Zargon's Gaze: Zargon close up in red light, fog and lightning (3D, title/stage.js)
//   plain    the logo and the menu over a dimmed view of the game (the first title screen; no 3D, for slower
//            computers, and what a browser without WebGL gets)
//
// The choice is kept in this browser (localStorage "hq.titleStyle") and set on the Settings screen (board/settings.js).
//
// What it owns: the look's class on #title, the backdrop's start and stop, the stored choice.
// What it does not own: the menu, its panels or what they do (js/board/title.js), or the 3D scenes (title/stage.js).

import { start, stop } from "./stage.js";
import { coverBoard } from "../board/view3d.js";

const TITLE_STYLES = [["hall", "The Hall"], ["gaze", "Malakor's Gaze"], ["plain", "Plain (no 3D)"]];
const KEY = "hq.titleStyle";
const store = {
  get: () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } },
  set: v => { try { localStorage.setItem(KEY, v); } catch (e) {} },
};
const title = () => document.getElementById("title");

function titleStyle() {
  const v = store.get();
  return TITLE_STYLES.some(([k]) => k === v) ? v : "hall";
}

// The backdrop layers, added once to #title: the 3D canvas, the lightning flash and the vignette.
function scaffold() {
  const t = title();
  if (t.querySelector(".ts-stage")) return;
  t.insertAdjacentHTML("afterbegin", `<canvas class="ts-stage" aria-hidden="true"></canvas>
    <div class="ts-flash" aria-hidden="true"></div><div class="ts-vignette" aria-hidden="true"></div>`);
}

async function apply(v) {
  const t = title();
  const show = k => { for (const [s] of TITLE_STYLES) t.classList.toggle("ts-" + s, s === k); };
  show(v);
  // The entrance (the logo rises, then the menu comes in) plays again each time the look changes.
  t.classList.remove("ts-enter"); void t.offsetWidth; t.classList.add("ts-enter");
  if (v === "plain") { stop(); coverBoard(false); return; }
  coverBoard(true);                                   // the board's 3D view rests while the title's scene plays
  if (!(await start(v, t.querySelector(".ts-stage"))) && titleStyle() === v) { show("plain"); coverBoard(false); }   // no WebGL
}

// The Settings screen: change the look (it changes behind the Settings panel at once).
function setTitleStyle(v) { store.set(v); if (!title().hidden) apply(v); }

// title.js calls these when the title screen shows and closes, and when it changes panel.
function titleShown() { scaffold(); apply(titleStyle()); }
function titleHidden() { stop(); coverBoard(false); }
function titlePanel(name) { title().dataset.panel = name; }

export { setTitleStyle, TITLE_STYLES, titleHidden, titlePanel, titleShown, titleStyle };
