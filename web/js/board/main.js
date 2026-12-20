// board/main.js: Entry point: render(), restart, the Escape key, boot. Loaded by index.html as a module.
// Split out of the single board.js (issue #8); the modules share state through core.js.
import { $, act, adopt, busyWhile, exploredSet, HERO_META, loadRoster, onRender, S, setStatus, showMsg, theHero, ui } from "./core.js";
import { renderBoard, renderDice, renderSide } from "./view.js";
import { checkNote, checkReveal, closeCard, closeNote, onDeck } from "./cards.js";
import { checkSpeech, combatLine, say } from "./voice.js";
import { closeHero, openHeroId } from "./hero.js";
import { closeMonster, openMonsterKey } from "./monsters.js";
import { armoryOpen, loadArmoryCards, renderArmory } from "./armory.js";
import { cancelSpellTarget, closeSpells, confirmSpellTarget, spellPick } from "./spells.js";
import { checkFx, checkHeroFx, fxBusy, fxQ, maybeResume, toast } from "./fx.js";
import { moveHero, openDoor } from "./turn.js";
import { openSpells } from "./spells.js";
import { render3d } from "./view3d.js";
import { checkDying } from "./dying.js";
import { closeAsk } from "./ask.js";
import { checkEnding, closeEnding } from "./ending.js";
import { checkSfx, sfx } from "./sfx.js";
import { bootTitle, titleEscape, titleGame } from "./title.js";
import { checkQuestBook } from "./questbook.js";
import { bootPhones, closePhones, phonesOpen } from "./phones.js";

// No browser menu on a right-click (Dave, 10 Dec 2026): the board is a game screen, and a stray right-click on the
// action bar or a card opened "Save Page As..." over the game. The 3D canvas already used right-drag to pan
// (OrbitControls); now nothing else shows the menu either. Text boxes (hero and campaign names) keep it, for paste.
document.addEventListener("contextmenu", e => {
  if (!(e.target instanceof Element && e.target.closest("input, textarea, [contenteditable]"))) e.preventDefault();
});

document.addEventListener("keydown", e => {
  if (e.key === "Enter" && !ui.title && ui.spellTarget && ui.spellTarget.target) {
    if (!document.querySelector(".modal-back:not([hidden]), #qnote:not([hidden]), #cardView:not([hidden])")) {
      e.preventDefault(); confirmSpellTarget(); return;
    }
  }
  if (e.key !== "Escape") return;
  if (ui.title) { titleEscape(); return; }
  if (phonesOpen()) { closePhones(); return; }
  if (!$("qnote").hidden) closeNote(); else if (!$("cardView").hidden) closeCard(); else if (!$("askModal").hidden) closeAsk(); else if (!$("endModal").hidden) closeEnding();
  else if (spellPick) closeSpells(); else if (ui.spellTarget) cancelSpellTarget(); else if (openMonsterKey) closeMonster(); else if (openHeroId) closeHero();
});

function render() {
  if (!S) return;
  titleGame();
  // Behind the title screen the board draws, but nothing pops up, plays or speaks; the first render after
  // Continue does it all, as if the page had just been opened (old notes, cards and lines are not replayed).
  if (ui.title) { renderBoard(); render3d(); renderSide(); renderDice(); return; }
  checkFx();                       // first, so newly queued attacks lock their Defend buttons before the sidebar draws,
  const fx = checkHeroFx();        // and hold a struck hero as they were before the fall check reads them
  maybeResume();
  renderBoard(); render3d(); renderSide(); renderDice(); checkReveal();
  // A quest note (a scroll: what was found, what happened) waits until the battle animation is over: it tells
  // the outcome (Dave, 12 Dec 2026: Clay's Star of the West scroll opened while his dice still rolled). fx.js
  // renders again when the last animation ends. Cards do not wait: a spell or potion card shows the action
  // itself, before its attack plays (the Genie), and the attack waits for it (fx.js waitOverlays).
  if (!fxBusy && !fxQ.length) checkNote();
  checkSpeech(); checkDying(); checkEnding(); checkSfx(); checkQuestBook();
  for (const [type, id] of fx) {
    const who = theHero(id, true);   // "Borin" or "The Dwarf" (issue #126: was "The Borin")
    if (type === "fall") {
      sfx("fall");
      toast(`${who} has fallen!`, "Only healing magic or a potion can save them now", "fall");
      if (!fxBusy && !fxQ.length) say(`${who} has fallen!`);    // otherwise the battle panel's voice says it
    } else if (type === "escape") {
      toast(`${who} escapes!`, "Up the stairway and out of the dungeon", "rise");
      say(`${who} escapes!`);
    } else toast(`${who} rises!`, `Back on their feet with ${S.heroes[id].hp ?? S.heroes[id].body} HP`, "rise");
  }
  // The round and turn banners wait for the battle too: the Defend roll that ends Zargon's turn plays first, and
  // a hero who falls to it gets their banner before "Zargon's turn is over" (Dave, 12 Dec 2026).
  if (!fxBusy && !fxQ.length) {
    if (ui.lastRound !== null && S.phase === "heroes" && (S.round||1) > ui.lastRound)
      toast("Malakor's turn is over", `Round ${S.round} · ${HERO_META[S.active].label}'s turn`);
    else if (ui.lastPhase === "heroes" && S.phase === "zargon")
      toast("Malakor's turn", S.options && S.options.zargonPlays ? "His monsters stir" : "Type go in Claude");
    ui.lastRound = S.round || 1; ui.lastPhase = S.phase;
  }
}

// ---------- A new game ----------
// The server builds the starting state (hqgm/rules/intents.py: new_game): it holds the hero stats and the quest map,
// and reveals the stairway room. Used when there is no game at all; Restart quest is on the title screen's menu
// (board/title.js).
async function newGame() {
  await busyWhile(async () => { if (await act("new_game", {})) ui.selected = null; });
}
window.addEventListener("hashchange", render);

// ---------- Boot ----------
(async function boot() {
  // Local client: the game store is the Python server this page was loaded from (see js/hqdb.js).
  // HQDB mimics the small slice of the claude.ai artifact db API that this board used:
  // db.doc(path).get() / .set(data) / .onSnapshot(cb, errCb).
  bootTitle();
  if (!window.HQDB) { $("banner").innerHTML = `<div class="who">Store client missing</div><div class="what">js/hqdb.js did not load. Start the board with "python -m hqgm".</div>`; return; }
  // After a reconnect the server re-sends the latest game/state. Its version may be lower than ours (the
  // server was restarted from a backup or a fresh save), so forget the old version and take what comes.
  ui.db = HQDB.connect({ onStatus: t => { if (t === "Connected") { ui.Sver = 0; showVersion(); } setStatus(t); } });
  loadArmoryCards().then(() => { if (S) render(); }).catch(() => {});   // weapon facts for the attack buttons
  const timer = setTimeout(() => showMsg("The game server isn't answering yet. Is \"python -m hqgm\" running?"), 10000);
  // Hero and monster names, colors and spell schools: needed by every render, so wait for them.
  for (;;) {
    try { await loadRoster(); break; } catch (e) { await new Promise(res => setTimeout(res, 2000)); }
  }
  bootPhones();                    // who plays from a phone, and the Phones button (issue #106)
  try { ui.db.doc("zargon/deck").onSnapshot(s => onDeck(s.exists ? s.data() : null), () => {}); } catch (e) {}
  // The campaign (gold and kit between quests) feeds the armory screen.
  try { ui.db.doc("campaign").onSnapshot(s => { ui.campaignDoc = s.exists ? s.data() : null; if (armoryOpen) renderArmory(); }, () => {}); } catch (e) {}
  ui.db.doc("game/state").onSnapshot(snap => {
    clearTimeout(timer); showMsg("");
    if (!snap.exists) {
      // Another campaign was opened (hqgm.store DocStore.switch, issues #66 and #67): the server already holds the
      // new save, so reload. A fresh page forgets everything it had seen of the old game (notes, cards, falls,
      // portraits, the 3D dungeon), so nothing of it replays, and the new campaign's parchment opens. The tab
      // comes back past the title screen only if it was in the game (board/title.js).
      if (S) { location.reload(); return; }
      // No game at all (game/state deleted): the server seeds one on start, so this is rare.
      ui.Sver = 0;
      if (!ui.busy) newGame();
      return;
    }
    // S is always the server's state, so a push is adopted even while a move animates (it is either the
    // same as a step reply or newer, such as a write from Claude). The server starts the next round by
    // itself after Zargon's turn (hqgm.rules.turns.settle).
    if (!adopt(snap.data(), snap.version)) return;
    render();
  }, err => { clearTimeout(timer); showMsg("Lost connection to the game server (" + err.code + "). Reconnecting…"); });
})();

// The build the server runs (/api/version, hqgm/version.py), on the title screen and the 2D sidebar's
// footer. Asked again on every reconnect: a restarted server may run newer code than the page was loaded from.
async function showVersion() {
  try {
    const v = await (await fetch("/api/version")).json();
    document.querySelectorAll(".app-version").forEach(el => { el.textContent = "v" + v.label; });
  } catch (e) {}
}

// For the console and the Playwright tests (tests/test_ui_smoke.py): modules keep their names to themselves,
// so the few the tests drive are put on window. S and db are read live (they change with every update).
onRender(render);         // every other module redraws through core.js requestRender / safeRender (issue #127)
Object.assign(window, { closeSpells, combatLine, exploredSet, moveHero, openDoor, openSpells, render, say, ui });
Object.defineProperty(window, "S", { get: () => S });
Object.defineProperty(window, "db", { get: () => ui.db });

export { newGame, render };
