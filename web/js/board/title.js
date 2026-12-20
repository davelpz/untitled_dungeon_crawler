// board/title.js: The title screen (issue #67): Continue, Quest book, New campaign, Load campaign, Settings, Credits,
// each choice but Continue a panel of its own on the title screen (the Quest book's drawing is board/questbook.js).
// A menu button on the board brings it back.
//
// What it owns: showing and hiding the title screen and its panels, the Load list (one card per campaign save
// slot, from /api/campaigns) and deleting a slot (two clicks; the server keeps the folder in saves/deleted/). The
// New campaign steps are board/newcampaign.js (issue #68).
// What it does not own: switching campaigns (the server does it, hqgm.server /api/campaigns, and every open board
// reloads when its game goes away: main.js), the game's own screens, or any rule.
//
// When it shows: whenever the board is opened in a new tab or window. A reload in the same tab goes straight back
// to the game (sessionStorage "bs.inGame"), so Ctrl+F5 after an update does not stop at the title. The owner's
// #zargon view never shows it. While it is up the board still draws behind it, but nothing pops up or speaks
// (main.js render() checks ui.title).
import { $, act, busyWhile, esc, HERO_META, peek, requestRender, S, ui } from "./core.js";
import { closeArmory, openArmory } from "./armory.js";
import { newCampaignBack, openNewCampaign } from "./newcampaign.js";
import { openQuestBook, setTitleBook } from "./questbook.js";
import { drawSettings } from "./settings.js";
import { titleHidden, titlePanel, titleShown } from "../title/backdrop.js";

const IN_GAME = "bs.inGame";
const session = {
  get: k => { try { return sessionStorage.getItem(k); } catch (e) { return null; } },
  set: (k, v) => { try { if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v); } catch (e) {} },
};
let campaigns = null;        // the last /api/campaigns answer; null with one save file (--save) or before it came
let armed = null, armTimer = null;

// ---------- showing it ----------
function showTitle(which = "menu") {
  ui.title = true;
  session.set(IN_GAME, null);
  $("title").hidden = false;
  document.body.classList.add("titled");
  titleShown();                                       // the look and its moving backdrop (title/backdrop.js)
  panel(which);
  refresh();
}
function closeTitle(force = false) {
  if (!S) return;                                     // nothing to go back to yet
  // Between quests the board is not used: stay on the title. force: a quest was just started or restarted (its
  // new game/state may not have arrived yet).
  if (between() && !force && !peek()) { panel("menu"); return; }
  ui.title = false;
  session.set(IN_GAME, "1");
  $("title").hidden = true;
  document.body.classList.remove("titled");
  titleHidden();
  requestRender();                                    // the parchment, cards and voice the title held back
}
function panel(name) {
  for (const p of document.querySelectorAll("#title .ts-panel")) p.hidden = p.dataset.panel !== name;
  titlePanel(name);
  $("tsMsg").textContent = "";
  if (name === "load") renderLoad();
  if (name === "new") openNewCampaign({ say: t => { $("tsMsg").textContent = t; },
                                        started: on => session.set(IN_GAME, on ? "1" : null) });
  if (name === "settings") drawSettings();
  if (name === "book") openQuestBook({ back: () => panel("menu"), done: () => closeTitle(true) });   // the armory is on the menu
  if (name === "armory") openArmory(); else closeArmory();
  // Back on the menu: Enter plays on (Continue, or between quests the Quest book), not the hidden Back button.
  if (name === "menu" && S) (between() ? $("tsBook") : $("tsContinue")).focus();
  if (name === "load" || name === "credits" || name === "settings" || name === "book" || name === "armory") document.querySelector(`#title .ts-panel[data-panel="${name}"] [data-back]`).focus();
}

// ---------- the campaigns ----------
async function refresh() {
  try {
    const r = await fetch("/api/campaigns", { cache: "no-store" });
    campaigns = r.ok ? await r.json() : null;
  } catch (e) { campaigns = null; }
  renderMenu();
  if (!$("tsLoad").hidden) renderLoad();
}
function current() { return campaigns && campaigns.slots.find(s => s.slug === campaigns.current); }
function questLine(c) {
  const q = c && c.quest;
  return q && q.n ? `Quest ${q.n}${q.name ? ": " + q.name : ""}` : "";
}
// Between quests (game/state phase "armory") there is no quest to go back to: the menu leads with the Quest book
// (start the next quest) and the Armory, and Continue and Restart quest are hidden. During a quest Continue leads.
const between = () => !!S && S.phase === "armory";
function renderMenu() {
  const cur = current();
  const line = cur ? [cur.name, questLine(cur)].filter(Boolean).join(" · ")
    : S && S.board ? `Quest ${S.board.quest}: ${S.board.name}` : "";
  $("tsContinue").hidden = !S || between();
  $("tsBook").hidden = !S;
  $("tsBook").classList.toggle("primary", between());
  $("tsArmoryBtn").hidden = !between();
  $("tsBookSub").textContent = between() ? "Start the next quest" : "";
  $("tsRestart").hidden = !S || between() || !S.board;
  $("tsContinueSub").textContent = line;
  // Enter plays on: Continue (or between quests the Quest book) takes the focus once it is there, unless the
  // player already moved it.
  const lead = between() ? $("tsBook") : $("tsContinue");
  if (S && !$("tsMenu").hidden && !$("title").contains(document.activeElement)) lead.focus();
  // One save file (--save): no slots, so nothing to start or load.
  $("tsNew").hidden = $("tsLoadBtn").hidden = campaigns === null;
}
function when(t) {
  if (!t) return "";
  return new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
// A slot's party, with the names that campaign gave its heroes (names: hero id -> name, issue #98).
function portraits(party, names = {}) {
  return party.map(id => {
    const m = HERO_META[id] || { label: id, type: id, init: (id[0] || "?").toUpperCase(), color: "#555" };
    const pic = ui.portraits[id] ? `<img alt="" src="${ui.portraits[id]}">` : `<span class="init">${esc(m.init)}</span>`;
    const t = m.type || m.label, tip = names[id] ? `${names[id]} (${t})` : t;
    return `<span class="ts-pt" style="--c:${esc(m.color)}" title="${esc(tip)}">${pic}</span>`;
  }).join("");
}
function renderLoad() {
  const list = $("tsSlots");
  if (!campaigns) { list.innerHTML = `<p class="ts-none">This server plays one save file, so there are no campaigns to load.</p>`; return; }
  list.innerHTML = campaigns.slots.map(c => {
    const open = c.slug === campaigns.current;
    const done = `${c.completed} quest${c.completed === 1 ? "" : "s"} completed`;
    const del = open ? "" : `<button type="button" class="ts-del" data-del="${esc(c.slug)}" title="Delete this campaign (a copy is kept in saves/deleted/)">${armed === c.slug ? "Click again to delete" : "Delete"}</button>`;
    return `<div class="ts-slot${open ? " open" : ""}" data-slug="${esc(c.slug)}">
      <div class="ts-party">${portraits(c.party || [], c.names || {})}</div>
      <div class="ts-info"><div class="ts-name">${esc(c.name)}${open ? ' <span class="ts-tag">Open now</span>' : ""}</div>
        <div class="ts-meta">${esc(c.questBookTitle || "")} · ${esc(done)}${questLine(c) ? " · " + esc(questLine(c)) : ""}</div>
        <div class="ts-meta dim">Last played ${esc(when(c.lastPlayed))}</div></div>
      <div class="ts-acts"><button type="button" class="brass" data-load="${esc(c.slug)}">${open ? "Continue" : "Load"}</button>${del}</div>
    </div>`;
  }).join("") || `<p class="ts-none">No campaigns saved yet.</p>`;
}
async function post(url, body, method = "POST") {
  try {
    const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    return r.ok && j.ok ? j : { ok: false, message: j.message || `The server said no (${r.status}).` };
  } catch (e) { return { ok: false, message: "The game server is not answering." }; }
}
// Loading or starting a campaign: the server switches its save, every open board (this one too) reloads with the
// new game (main.js), and this tab comes back straight into the game, not to the title.
async function openCampaign(slug) {
  if (campaigns && slug === campaigns.current) { closeTitle(); return; }
  session.set(IN_GAME, "1");
  $("tsMsg").textContent = "Opening the campaign…";
  const res = await post(`/api/campaigns/${encodeURIComponent(slug)}/open`);
  if (!res.ok) { session.set(IN_GAME, null); $("tsMsg").textContent = res.message; }
}
async function deleteCampaign(slug) {
  if (armed !== slug) {                                  // the first click asks
    armed = slug; clearTimeout(armTimer);
    armTimer = setTimeout(() => { armed = null; renderLoad(); }, 4000);
    renderLoad();
    return;
  }
  armed = null; clearTimeout(armTimer);
  const res = await post(`/api/campaigns/${encodeURIComponent(slug)}`, null, "DELETE");
  $("tsMsg").textContent = res.ok ? "Deleted. A copy is kept in the saves/deleted folder." : res.message;
  await refresh();
}

// ---------- wiring ----------
$("tsContinue").addEventListener("click", () => closeTitle());
$("tsNew").addEventListener("click", () => panel("new"));
$("tsBook").addEventListener("click", () => panel("book"));
$("tsLoadBtn").addEventListener("click", () => { panel("load"); refresh(); });
$("tsCreditsBtn").addEventListener("click", () => panel("credits"));
$("tsSettingsBtn").addEventListener("click", () => panel("settings"));
for (const b of document.querySelectorAll("#title [data-back]")) b.addEventListener("click", () => panel("menu"));
$("tsSlots").addEventListener("click", e => {
  const load = e.target.closest("[data-load]"), del = e.target.closest("[data-del]");
  if (load) openCampaign(load.dataset.load);
  else if (del) deleteCampaign(del.dataset.del);
});
$("ncBack").addEventListener("click", () => { if (!newCampaignBack()) panel("menu"); });
$("menuBtn").addEventListener("click", () => showTitle());
$("tsArmoryBtn").addEventListener("click", () => panel("armory"));
// The game's way to the title screen between quests (board/questbook.js): at the quest book, or at the menu.
setTitleBook(() => showTitle("book"), () => showTitle());

// Restart quest (moved here from the board's footer, Dave, 11 Dec 2026: not part of playing, and easy to hit there
// by accident). Two clicks, like deleting a campaign: the first asks, the second restarts. The server builds the
// starting state again (the new_game action, hqgm.rules.intents.new_game) and the game goes on from it.
let restartArmed = false, restartTimer = null;
const RESTART_SUB = "Back to the start of this quest";
$("tsRestart").addEventListener("click", async () => {
  if (!restartArmed) {
    restartArmed = true;
    $("tsRestartSub").textContent = "Click again to restart: the quest begins again";
    clearTimeout(restartTimer);
    restartTimer = setTimeout(() => { restartArmed = false; $("tsRestartSub").textContent = RESTART_SUB; }, 4000);
    return;
  }
  restartArmed = false; clearTimeout(restartTimer); $("tsRestartSub").textContent = RESTART_SUB;
  const ok = await busyWhile(() => act("new_game", {}));      // false too while a move is on its way
  if (ok) { ui.selected = null; closeTitle(true); }
  else $("tsMsg").textContent = "The quest could not be restarted.";
});

// Escape: back from a panel to the menu (main.js calls this while the title is up).
function titleEscape() {
  if (!$("tsNewPanel").hidden && newCampaignBack()) return;    // a step back within New campaign
  if ($("tsMenu").hidden) panel("menu");
}
// The game arrived or changed: Continue needs a game to go back to, and between quests the menu changes.
function titleGame() { if (ui.title) renderMenu(); }

// At load: the title, unless this tab was already playing or this is the owner's peek view.
function bootTitle() {
  if (peek() || session.get(IN_GAME)) { $("title").hidden = true; ui.title = false; return; }
  showTitle();
}

export { bootTitle, closeTitle, showTitle, titleEscape, titleGame };
