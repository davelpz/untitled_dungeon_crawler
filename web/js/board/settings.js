// board/settings.js: The Settings screen (issue #70, redesigned in issue #157), a panel of the title screen: who plays
// Zargon, the board view, the voice and sound, every 3D option, and the keyboard. It is the only place these are set:
// the game screen keeps just the Menu button and the 3D camera buttons.
//
// Layout (issue #157): four tabs, Zargon, Board & 3D, Sound and Keys, each saying who its settings affect. Every
// setting carries its explanation under its name (no hover tooltips, which a tablet never shows). A choice of a few
// options is a row of buttons (radio inputs underneath, so the keyboard and screen readers work as for any radio
// group); an on/off setting is a switch (a checkbox underneath). Each control keeps the id it had before.
//
// What it owns: drawing the controls from the current values and handing each change to the module that owns
// the setting. What it does not own: the settings themselves. Each stays where it was, stored as it was
// (localStorage), so nothing changes for a browser that already played: the view and the 3D options in
// board/view3d.js ("bs.boardView", "bs.settings3d"), the title screen's look in title/backdrop.js
// ("bs.titleStyle"), the voice in board/voice.js ("bs.voice", and "bs.voiceSource"
// for server or browser voice), the sound effects in board/sfx.js ("bs.sfx"), the renderer in js/renderer.js
// ("bs.renderer").
// Who plays Zargon is the campaign's, not this browser's: game/state autoZargon and zargonVoice (issue #105), sent to
// the server so every screen at the table shows the same. The three choices on the Zargon tab are made of those two.
import { $, act, esc, S } from "./core.js";
import { backend3d, hasWebGL2, saveSetting, setMode, settings3d, viewMode } from "./view3d.js";
import { setVoice, setVoiceSource, voiceOn, voiceSources } from "./voice.js";
import { setSfxLevel, SFX_LEVELS, sfxLevel } from "./sfx.js";
import { KEYS } from "./keys.js";
import { rendererChoice, RENDERERS, setRendererChoice } from "../renderer.js";
import { setTitleStyle, TITLE_STYLES, titleStyle } from "../title/backdrop.js";

const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
// The action bar's shortcut keys (board/keys.js), listed on the Keys tab.
const KEY_NAMES = { roll: "Roll to move", undo: "Take back move", attack: "Attack", cast: "Cast spell",
  treasure: "Search treasure", doors: "Search doors", traps: "Search traps", ask: "Ask Malakor", end: "End turn" };

// ---------- The pieces every tab is made of ----------
// One setting: its name and explanation on the left, its control on the right. cls: "off" greys it out.
function row(label, help, control, cls = "") {
  return `<div class="st-row${cls ? " " + cls : ""}"><div class="st-text"><div class="st-label">${esc(label)}</div>` +
    (help ? `<div class="st-help">${help}</div>` : "") + `</div>${control}</div>`;
}
// A row of buttons: radio inputs named `id` in a group with that id. options: [value, text, disabled, small text].
function seg(id, value, options, label) {
  return `<div class="st-seg" id="${id}" role="radiogroup" aria-label="${esc(label)}">` + options.map(([v, t, off, sub]) =>
    `<label><input type="radio" name="${id}" value="${esc(v)}"${String(v) === String(value) ? " checked" : ""}${off ? " disabled" : ""}>` +
    `<span>${esc(t)}${sub ? `<small>${esc(sub)}</small>` : ""}</span></label>`).join("") + `</div>`;
}
// An on/off switch: a checkbox with that id.
function toggle(id, on, label) {
  return `<label class="st-switch"><input type="checkbox" role="switch" id="${id}" aria-label="${esc(label)}"${on ? " checked" : ""}><span></span></label>`;
}
const SCOPE = {
  campaign: `<span class="st-scope camp" title="Kept in the save: every screen at the table shows the same">This campaign &middot; every screen</span>`,
  here: `<span class="st-scope here" title="Kept in this browser: each screen at the table keeps its own">This screen only</span>`,
};
function head(title, scope) { return `<div class="st-head"><h3>${esc(title)}</h3>${SCOPE[scope]}</div>`; }

// ---------- Zargon ----------
// Who can speak for Zargon (/api/zargon): asked each time the screen opens, so a sign-in made meanwhile shows up.
let zargonInfo = null;
async function loadZargon() {
  try { zargonInfo = await (await fetch("/api/zargon")).json(); } catch { zargonInfo = null; }
  drawZargon();
}
// The three ways to play him, from the two settings in the save.
const whoNow = () => (!S.autoZargon ? "app" : S.zargonVoice ? "voice" : "table");
// The model the voice card offers when it is chosen: the one last used here, else the first the server lists.
const LAST_VOICE = "bs.lastZargonVoice";
function lastVoice() {
  let v = null;
  try { v = localStorage.getItem(LAST_VOICE); } catch {}
  const keys = zargonInfo ? zargonInfo.models.map(m => m.key) : [];
  return keys.includes(v) ? v : keys[0] || "opus";
}
const VOICE_NOTES = { opus: "richest", sonnet: "balanced", haiku: "cheapest" };
const ICONS = {
  app: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 5h16v11H8l-4 4V5z"/><path d="M8 10h8M8 13h5"/></svg>`,
  table: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3l2.5 5 5.5.8-4 3.9.9 5.5L12 15.6 7.1 18.2 8 12.7 4 8.8 9.5 8z"/></svg>`,
  voice: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3a3 3 0 013 3v6a3 3 0 01-6 0V6a3 3 0 013-3z"/><path d="M5 11a7 7 0 0014 0M12 18v3"/></svg>`,
};
function card(key, title, text, facts, now, extra = "") {
  const on = key === now;
  // Not a <label>: the voice card holds controls of its own. Its radio is laid over the whole card instead (board.css).
  return `<div class="st-card${on ? " on" : ""}"><input type="radio" name="stWho" value="${key}" aria-label="${esc(title)}"${on ? " checked" : ""}>` +
    `<span class="st-radio"></span><span class="st-ic">${ICONS[key]}</span><span class="st-card-text">` +
    `<span class="st-card-title">${esc(title)}</span><span class="st-card-desc">${text}</span>` +
    `<span class="st-facts">${facts.map(f => `<span>${esc(f)}</span>`).join("")}</span>${on ? extra : ""}</span></div>`;
}
// The voice card's own part: the model, and whether Claude can be reached (with this campaign's real spending).
function voicePart() {
  const z = zargonInfo, models = z ? z.models : S.zargonVoice ? [{ key: S.zargonVoice, label: S.zargonVoice }] : [];
  const pick = seg("stWords", S.zargonVoice, models.map(m => [m.key, m.label.replace(/^Claude /, ""), false, VOICE_NOTES[m.key]]), "His voice");
  let status = "";
  if (z && !z.ok) status = `<div class="st-status bad"><span class="st-dot"></span><span id="stZargonNote">Claude cannot be reached from this computer, so he plays in silence. ${esc(z.why || "")}</span></div>`;
  else if (z) {
    const spent = z.calls ? `this campaign so far: ${z.calls} answer${z.calls === 1 ? "" : "s"}, about $${z.cost.toFixed(2)}` : "no answers yet this campaign";
    status = `<div class="st-status"><span class="st-dot"></span><span id="stZargonNote">Claude is connected on this computer &middot; ${spent}.</span></div>`;
  }
  return `<span class="st-sub">${row("His voice", "A bigger model writes richer lines and costs more for each answer.", pick)}${status}</span>`;
}
function drawZargon() {
  const box = $("stZargon");
  if (!box || !S) return;
  const now = whoNow(), z = zargonInfo;
  box.innerHTML = `<div class="st-cards" id="stWho" role="radiogroup" aria-label="Who plays Malakor">` +
    card("app", "Claude, in the Claude app", "On each of his turns, type <b>go</b> in Claude. Claude plans every monster's move, attack and spell itself.",
         ["Claude decides the moves", "Waits for “go”", "Needs the Claude app connected"], now) +
    card("table", "The table, in silence", "The monsters move the moment the heroes are done, by the game's own tactics. Nobody speaks for him.",
         ["Plays at once", "No Claude", "Free"], now) +
    card("voice", "The table, with Claude as his voice", "The same tactics move the monsters. Claude speaks his lines, chooses the hero he hates and the " +
         "spell he wants, answers your questions, has the last word when a quest ends and remembers the campaign.",
         ["Plays at once", "Claude speaks and steers", z && !z.ok ? "Needs a Claude API account" : "Paid for each answer"], now, voicePart()) +
    `</div>`;
}
// A card chosen: the voice first, then whether the table plays him, so a turn that starts at once has its voice.
async function chooseWho(who) {
  if (who === "app") await act("auto_zargon", { on: false });
  else {
    await act("zargon_voice", { model: who === "voice" ? lastVoice() : "" });
    await act("auto_zargon", { on: true });
  }
  drawZargon();
}

// ---------- Board & 3D ----------
// Under the renderer: what the 3D view draws with now and, once another is chosen, a button that reloads the
// page, because the renderer is made only once. (A reload in the same tab goes back into the game.)
const drawnWith = rendererChoice();
function rendererNote() {
  const now = { webgpu: "WebGPU", webgl: "WebGL 2" }[backend3d()];
  if (rendererChoice() !== drawnWith) return `Changes when the page reloads. <button type="button" id="stReload">Reload now</button>`;
  return now ? `Drawing with ${now}.` : "";
}
function boardTab() {
  const s = settings3d(), flat = viewMode() !== "3d", off = flat ? "off" : "";
  return head("Board & 3D", "here") +
    row("View", "The flat board, or the table in 3D.",
        seg("stView", viewMode(), [["2d", "2D"], ["3d", "3D", !hasWebGL2]], "View")) +
    (hasWebGL2 ? "" : `<p class="st-note">This browser has no WebGL 2, so the 3D view cannot be drawn.</p>`) +
    row("Title screen", "The scene behind the menu.", seg("stTitle", titleStyle(), TITLE_STYLES.map(([v, t]) => [v, t.replace(/ \(no 3D\)$/, "")]), "Title screen")) +
    `<div class="st-sec${flat ? " off" : ""}" id="st3d">3D table${flat ? `<span> &middot; used in the 3D view</span>` : ""}</div>` +
    row("Graphics", "Light: fewer pixels, smaller shadows and only the nearest torches, for slower computers.",
        seg("stGfx", s.gfx, [["full", "Full"], ["light", "Light"]], "Graphics"), off) +
    row("Walls", "Cutaway lowers the walls between you and the spot you look at.",
        seg("stWalls", s.walls, [["cut", "Cutaway"], ["full", "Full"], ["low", "Low"]], "Walls"), off) +
    row("Textures", "Painted floors and walls, or simple drawn ones.", seg("stTex", s.tex, [["painted", "Painted"], ["drawn", "Simple"]], "Textures"), off) +
    row("Camera speed", "How fast the camera glides and turns.", seg("stCam", s.camSpeed, [[0.6, "Slow"], [1, "Normal"], [1.6, "Fast"]], "Camera speed"), off) +
    row("Camera follows the action", "Glides to the hero whose turn it is, and on Malakor's turn to each monster that moves or attacks.",
        toggle("stFollow", s.follow, "Camera follows the action"), off) +
    row("Torchlight", "Flickering light from the torches on the walls.", toggle("stTorch", s.torches, "Torchlight"), off) +
    `<details class="st-adv${flat ? " off" : ""}"><summary>Advanced</summary>` +
    row("Renderer", "Auto uses WebGPU when this computer has it, otherwise WebGL 2.", seg("stRenderer", rendererChoice(), RENDERERS, "Renderer")) +
    `<p class="st-note" id="stRendererNote">${rendererNote()}</p></details>`;
}

// ---------- Sound ----------
function soundTab() {
  const src = voiceSources(), both = src.server && src.browser;
  return head("Sound", "here") +
    row("Voice", "Reads Vaelen's story aloud, calls out what happens, and speaks Malakor's lines.", toggle("stVoice", voiceOn, "Voice")) +
    (both ? row("Voice from", "This computer's voice (Kokoro) sounds more natural; the browser's own voice is the fallback.",
                seg("stVoiceSrc", src.using, [["server", "This computer"], ["browser", "The browser"]], "Voice from"), voiceOn ? "" : "off") : "") +
    row("Sound effects", "Footsteps, blows, doors and spells.", seg("stSfx", sfxLevel(), SFX_LEVELS.map((n, i) => [i, cap(n)]), "Sound effects"));
}

// ---------- Keys ----------
function keysTab() {
  return head("Keys", "here") +
    `<p class="st-keys">${Object.entries(KEY_NAMES).map(([a, n]) => `<span><kbd>${esc(KEYS[a].show)}</kbd> ${esc(n)}</span>`).join("")}</p>` +
    `<p class="st-note">In 3D: Q and E orbit, F centres on the hero, R turns them, + and - zoom. Escape closes a pop-up.</p>`;
}

// ---------- The screen ----------
const TABS = [["zargon", "Malakor"], ["board", "Board & 3D"], ["sound", "Sound"], ["keys", "Keys"]];
const TAB_ICONS = {
  zargon: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2c-4 0-7 3-7 7 0 2.5 1.2 4.3 3 5.5V18h8v-3.5c1.8-1.2 3-3 3-5.5 0-4-3-7-7-7zM9.5 9a1.5 1.5 0 110 3 1.5 1.5 0 010-3zm5 0a1.5 1.5 0 110 3 1.5 1.5 0 010-3zM9 19h6v2H9z"/></svg>`,
  board: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2l9 5-9 5-9-5 9-5z"/><path d="M3 12l9 5 9-5M3 17l9 5 9-5"/></svg>`,
  sound: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16 9a4 4 0 010 6M18.5 6.5a8 8 0 010 11"/></svg>`,
  keys: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></svg>`,
};
let tab = "zargon";                           // the tab open now, kept while the page lives
function showTab(name) {
  tab = name;
  for (const b of document.querySelectorAll("#stBody .st-tab")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
  for (const p of document.querySelectorAll("#stBody [data-pane]")) p.hidden = p.dataset.pane !== name;
}
function drawSettings() {
  $("stBody").innerHTML =
    `<div class="st-tabs" role="tablist">${TABS.map(([k, t]) =>
      `<button type="button" class="st-tab" role="tab" data-tab="${k}" aria-selected="false">${TAB_ICONS[k]}${esc(t)}</button>`).join("")}</div>` +
    `<div class="st-pane" data-pane="zargon">${head("Who plays Malakor?", "campaign")}` +
      `<p class="st-lead">Who moves the monsters on his turn, and whether he speaks.</p><div id="stZargon"></div></div>` +
    `<div class="st-pane" data-pane="board">${boardTab()}</div>` +
    `<div class="st-pane" data-pane="sound">${soundTab()}</div>` +
    `<div class="st-pane" data-pane="keys">${keysTab()}</div>`;
  showTab(tab);
  drawZargon();
  loadZargon();
}

$("stBody").addEventListener("change", e => {
  const t = e.target, v = t.type === "checkbox" ? t.checked : t.value;
  switch (t.name || t.id) {
    // The server's answer is the truth: if it said no (not connected), the cards go back to what the save holds.
    case "stWho": chooseWho(v); break;
    case "stWords":
      try { localStorage.setItem(LAST_VOICE, v); } catch {}
      act("zargon_voice", { model: v }).then(drawZargon);
      break;
    case "stView": setMode(v); drawSettings(); break;          // drawn again: the 3D group greys out or comes back
    case "stTitle": setTitleStyle(v); break;
    case "stVoice": setVoice(v); drawSettings(); break;
    case "stVoiceSrc": setVoiceSource(v); break;
    case "stSfx": setSfxLevel(Number(v)); break;
    case "stGfx": saveSetting("gfx", v); break;
    case "stRenderer": setRendererChoice(v); $("stRendererNote").innerHTML = rendererNote(); break;
    case "stWalls": saveSetting("walls", v); break;
    case "stCam": saveSetting("camSpeed", Number(v)); break;
    case "stTex": saveSetting("tex", v); break;
    case "stTorch": saveSetting("torches", v); break;
    case "stFollow": saveSetting("follow", v); break;
  }
});
$("stBody").addEventListener("click", e => {
  if (e.target.id === "stReload") location.reload();
  const t = e.target.closest(".st-tab");
  if (t) showTab(t.dataset.tab);
});

export { drawSettings };
