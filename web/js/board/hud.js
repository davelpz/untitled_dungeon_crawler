// board/hud.js: the pieces of the 3D game HUD (issue #57) that are not layout: the action bar's icons, the stat
// icons and portraits on the hero rail, Zargon's card, the turn banner's sweep and the log drawer. board.css
// ("Game HUD") places the sidebar's parts over the 3D board; view.js draws them and asks here for the extras.
//
// What it does not own: what a button does or whether it is offered (view.js, from S.options), and the portraits'
// pictures, which view3d.js photographs from the 3D models (board3d/portraits.js portrait()) into ui.portraits.
// The icons are our own simple line drawings (24 x 24, stroke = currentColor), not taken from any game.
import { $, esc, ui } from "./core.js";

const P = {
  dice: `<rect x="3.5" y="3.5" width="17" height="17" rx="3.5"/><circle cx="8.5" cy="8.5" r="1.3" fill="currentColor"/><circle cx="15.5" cy="15.5" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/>`,
  undo: `<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>`,
  sword: `<path d="M14.5 3.5H20.5V9.5L10 20l-3.5-3.5z"/><path d="m5 13 6 6M3 21l3-3"/>`,
  bow: `<path d="M5 3c8 2 14 8 16 16"/><path d="M5 3 21 19"/><path d="M15 9l4-4M19 5h-3M19 5v3"/>`,
  axe: `<path d="M14 4c3 0 6 3 6 6l-6-1z"/><path d="M14 4 5 20"/>`,
  fist: `<path d="M7 11V7.5a1.5 1.5 0 0 1 3 0V10m0-1.5v-1a1.5 1.5 0 0 1 3 0V10m0-1a1.5 1.5 0 0 1 3 0v1.5m0-.5a1.5 1.5 0 0 1 3 0V14a7 7 0 0 1-7 7h-1a6 6 0 0 1-6-6v-2a2 2 0 0 1 2-2h2"/>`,
  spell: `<path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M5.6 18.4l2.8-2.8M15.6 8.4l2.8-2.8"/><circle cx="12" cy="12" r="2"/>`,
  chest: `<path d="M3 10a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v9H3z"/><path d="M3 12h18M10.5 12v3h3v-3"/>`,
  door: `<path d="M5 21V8a7 7 0 0 1 14 0v13z"/><path d="M5 21h14M12 3v18"/><circle cx="14.5" cy="13" r=".9" fill="currentColor"/>`,
  trap: `<path d="M3 20h18M5 20l2.5-8L10 20M10 20l2-11 2 11M14 20l2.5-8L19 20"/>`,
  ask: `<path d="M9 9a3 3 0 1 1 4.5 2.6c-1 .6-1.5 1.3-1.5 2.4v.5"/><circle cx="12" cy="18" r=".9" fill="currentColor"/><circle cx="12" cy="12" r="9.5"/>`,
  end: `<path d="M6 3h12M6 21h12M7 3c0 5 10 5 10 9s-10 4-10 9M17 3c0 5-10 5-10 9s10 4 10 9"/>`,
  free: `<path d="M4 20c4-2 4-6 8-8s4-6 8-8"/><path d="m8 8 2 2M14 14l2 2"/>`,
  lift: `<path d="M12 21V8M7 12l5-5 5 5"/><path d="M5 3h14"/>`,
  tool: `<path d="M14.5 6.5a4 4 0 0 0 5 5L14 17l-7 4-1-1 4-7z"/><path d="m14.5 6.5 3-3"/>`,
  ally: `<circle cx="9" cy="7" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><path d="M17 8v6M14 11h6"/>`,
  armory: `<path d="M12 3 4 6v6c0 5 3.4 8 8 9 4.6-1 8-4 8-9V6z"/><path d="M9 12l2 2 4-4"/>`,
  keep: `<path d="M5 12l5 5L20 7"/>`,
  bolt: `<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>`,
  boot: `<path d="M5 17h14v3H5zM7 17V9l4-2 3 5h5v5"/>`,
};
const svg = (name, cls = "ic") => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name]}</svg>`;

// An action button's icon, from its label (view.js names every button in words; the words stay as its caption).
const RULES = [
  [/^(roll|rolled)/i, "dice"], [/^(move|moving) \(/i, "boot"], [/^(take back|cancel move|cancel spell)/i, "undo"], [/^shoot/i, "bow"], [/^throw/i, "axe"],
  [/\(fists\)|\(1 die\)$/, "fist"], [/^attack/i, "sword"], [/^(reckless strike|shield bash|piercing shot|arcane surge)/i, "bolt"],
  [/^(cast|targeting|change spell)/i, "spell"], [/^search treasure/i, "chest"],
  [/^search doors/i, "door"], [/^search traps/i, "trap"], [/^ask/i, "ask"], [/^end t/i, "end"],
  [/^(break free|free the)/i, "free"], [/^pick up/i, "lift"], [/^through the door/i, "door"],
  [/^take the gold/i, "chest"], [/^put down/i, "lift"], [/^disarm/i, "tool"], [/^(move|moving) .+\(\d+ sq/i, "ally"],
  [/armory/i, "armory"], [/^reroll/i, "dice"], [/^keep/i, "keep"],
];
function actionIcon(label) {
  const hit = RULES.find(([re]) => re.test(label));
  return hit ? svg(hit[1]) : "";
}

// The four stats on a rail card: Body (heart), Mind (a star), Attack (sword), Defend (shield).
const STAT = {
  body: `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 21s-8-5.2-8-11a4.5 4.5 0 0 1 8-2.8A4.5 4.5 0 0 1 20 10c0 5.8-8 11-8 11z"/></svg>`,
  mind: `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="m12 2 2.6 6.9L22 9.3l-5.8 4.6 2 7.1L12 17l-6.2 4 2-7.1L2 9.3l7.4-.4z"/></svg>`,
  atk: `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M14.5 3.5h6v6L10 20l-3.5-3.5z"/><path d="m5 13 6 6M3 21l3-3"/></svg>`,
  def: `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2 4 5v6c0 5 3.4 9.3 8 11 4.6-1.7 8-6 8-11V5z"/></svg>`,
};
function statHtml(kind, value, title, max) {
  return `<span class="stat ${esc(kind)}" title="${esc(title)}">${STAT[kind] || ""}<span>${esc(value)}${max != null ? `<small>/${esc(max)}</small>` : ""}</span></span>`;
}

// Zargon's card until there is a Zargon model to photograph: a hooded shape with two red eyes, drawn here.
const ZARGON_SVG = `<svg viewBox="0 0 120 104" aria-hidden="true">
  <path d="M60 10c-22 0-34 20-36 46-1 16-6 30-14 48h100c-8-18-13-32-14-48C94 30 82 10 60 10z" fill="#140809" stroke="#3a1015" stroke-width="2"/>
  <path d="M60 30c-13 0-20 12-20 26 0 9 8 18 20 18s20-9 20-18c0-14-7-26-20-26z" fill="#050203"/>
  <g class="eyes" fill="#ff3a2a"><ellipse cx="52" cy="54" rx="4" ry="2.2"/><ellipse cx="68" cy="54" rx="4" ry="2.2"/></g>
  <g fill="#ff3a2a" opacity=".35"><ellipse cx="52" cy="54" rx="9" ry="5"/><ellipse cx="68" cy="54" rx="9" ry="5"/></g>
</svg>`;
function renderZargonCard(S) {
  const z = $("zcard");
  z.classList.toggle("on", !!S && S.phase === "zargon");
  const want = ui.portraits.zargon ? `img:${ui.portraits.zargon.length}` : "svg";
  if (z.dataset.pt !== want) {
    z.dataset.pt = want;
    z.querySelector(".pt").innerHTML = ui.portraits.zargon ? `<img alt="" src="${ui.portraits.zargon}">` : ZARGON_SVG;
  }
}

// The banner sweeps in when the turn changes hands (a new hero, Zargon, the armory): its headline is the key.
let bannerKey = null;
function sweepBanner() {
  const b = $("banner"), who = b.querySelector(".who"), key = who ? who.textContent : "";
  if (key === bannerKey) return;
  const first = bannerKey === null;
  bannerKey = key;
  if (first) return;                      // not on page load
  b.classList.remove("sweep");
  void b.offsetWidth;                     // restart the animation
  b.classList.add("sweep");
}

// The log drawer: the last few lines show; the Log button (or L) opens the whole log.
function toggleLog(open) {
  const box = $("hudLog"), on = open ?? !box.classList.contains("open");
  box.classList.toggle("open", on);
  $("logToggle").setAttribute("aria-expanded", String(on));
  $("logToggle").textContent = on ? "Close" : "Log";
  const log = $("log"); log.scrollTop = log.scrollHeight;
}
$("logToggle").addEventListener("click", () => toggleLog());
document.addEventListener("keydown", e => {
  if (e.key.toLowerCase() !== "l" || e.ctrlKey || e.altKey || e.metaKey || !document.body.classList.contains("is3d")) return;
  if (e.target.closest && e.target.closest("input, textarea, select")) return;
  if (document.querySelector(".modal-back:not([hidden]), #qnote:not([hidden]), #cardView:not([hidden]), #title:not([hidden])")) return;
  toggleLog();
});

export { actionIcon, renderZargonCard, statHtml, sweepBanner };
