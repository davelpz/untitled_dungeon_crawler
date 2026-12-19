// board/questbook.js: The Quest book (issue #69): the campaign's quests in order, where the party stands, and
// Start for the quest that may be played next. Between quests the players start quests here, not Claude.
//
// It is a panel of the title screen, like Load and Settings, and only there (Dave, 11 Dec 2026: it used to open
// as a window over the board, while the title's other choices stay on the title screen). The title screen
// (board/title.js) shows the panel and calls openQuestBook with its hooks; in the game, the action bar's "Quest
// book" button between quests and the book opening by itself bring up the title screen at this panel.
//
// What it owns: the panel's contents, opening the title at it by itself once a quest's ending scroll has been read
// (once per ending), and the party's gold and kit at a glance (the armory is on the title's menu). What it does not own:
// which quests may be started (the server: GET /api/questbook from hqgm.rules.campaign.quest_book_status, and the
// start_quest action checks again), starting one (the start_quest action; the new quest arrives as game/state like
// any other), the title screen itself (board/title.js), or the armory (board/armory.js).
import { $, act, busyWhile, esc, HERO_META, peek, requestRender, S, ui } from "./core.js";
import { cardThumb } from "./cards.js";

let book = null;              // the last /api/questbook answer
let hooks = { back() {}, done() {} };   // from the title: back() to its menu, done() closes it for the game
let showTitleBook = () => {};           // the title screen, opened at this panel (set by board/title.js)
let showTitleMenu = () => {};           // the title screen at its menu
let shownFor = null;          // the ending (note id) the book last opened by itself for
let starting = false;         // a quest was just started here: until its game/state comes, do not bring the title back
const STATUS = { done: "Completed", next: "Next quest", lost: "Lost: play it again", locked: "Locked", missing: "Not ready yet" };

// board/title.js: how to bring up the title screen at the quest book (a function, as title.js imports this module).
function setTitleBook(book, menu) { showTitleBook = book; showTitleMenu = menu; }
// In the game (the action bar's button): the title screen at the quest book.
function openQuestBookInTitle() { showTitleBook(); }

// The title screen's panel opened: fill it.
async function openQuestBook(titleHooks) {
  hooks = titleHooks;
  $("tsQbMsg").textContent = "";
  $("tsQbBody").innerHTML = `<p class="qb-wait">Opening the quest book…</p>`;
  try {
    const r = await fetch("/api/questbook", { cache: "no-store" });
    book = r.ok ? await r.json() : null;
  } catch (e) { book = null; }
  draw();
}
const questBookOpen = () => !!ui.title && !$("tsBookPanel").hidden;

function party() {
  const c = ui.campaignDoc;
  const ids = (c && c.party) || (S && S.order) || [];
  return ids.map(id => {
    const h = (c && c.heroes && c.heroes[id]) || {}, m = HERO_META[id] || { label: id, color: "#555" };
    const slots = h.slots || {};
    const slotLabels = [["mainHand", "Main"], ["offHand", "Off-Hand"], ["body", "Body"], ["accessory", "Accessory"]];
    const kit = Object.keys(slots).length
      ? slotLabels.filter(([k]) => slots[k]).map(([k, lab]) => cardThumb(slots[k], "armory", "", lab))
      : [...(h.weapon ? [cardThumb(h.weapon, "armory", "", "Weapon")] : []), ...(h.armor || []).map(a => cardThumb(a, "armory", "", "Armor"))];
    return `<div class="qb-hero"><div class="qb-hn"><span class="dot" style="background:${esc(m.color)}"></span>${esc(m.label)}
        <span class="qb-gold">${h.gold || 0} gold</span></div><div class="qb-kit">${kit.join("") || '<span class="dim">No kit yet</span>'}</div></div>`;
  }).join("");
}
function draw() {
  if (!book || !book.ok) { $("tsQbBody").innerHTML = `<p class="qb-wait">The quest book could not be read.</p>`; return; }
  $("tsQbTitle").textContent = book.title;
  const playing = !book.between && book.playing;
  $("tsQbSub").textContent = book.between ? "Between quests: choose the next one." : `Quest ${book.playing} is in progress.`;
  const rows = book.quests.map(q => {
    const here = playing && q.n === book.playing;
    const can = book.between && (q.n === book.next || book.replay.includes(q.n));
    const tag = here ? "In progress" : STATUS[q.status] || q.status;
    return `<li class="qb-q ${esc(q.status)}${here ? " here" : ""}"><span class="qb-n">${q.n}</span>
        <span class="qb-name">${esc(q.name || (here && S.board && S.board.name) || "Quest " + q.n)}</span><span class="qb-tag">${esc(tag)}</span>
        ${can ? `<button type="button" class="brass" data-start="${q.n}">${q.status === "lost" ? "Play again" : "Start"}</button>` : ""}</li>`;
  }).join("");
  const done = book.finished ? `<p class="qb-done">Every quest in the book is done. Well fought!</p>` : "";
  $("tsQbBody").innerHTML = `${book.between ? `<div class="qb-party">${party()}</div>` : ""}${done}<ol class="qb-list">${rows}</ol>`;
}

// Start a quest: the title screen closes and the game goes on with the new quest.
$("tsQbBody").addEventListener("click", async e => {
  const b = e.target.closest("[data-start]"); if (!b) return;
  for (const x of $("tsQbBody").querySelectorAll("[data-start]")) x.disabled = true;
  $("tsQbMsg").textContent = "Setting up the quest…";
  const ok = await busyWhile(() => act("start_quest", { quest: +b.dataset.start }));
  if (ok) { starting = true; hooks.done(); requestRender(); }   // its parchment opens with the new game/state
  else { $("tsQbMsg").textContent = "The quest could not be started."; draw(); }
});

// After every render: once Claude has ended the quest (phase "armory") and its ending scroll is read (and nothing
// else is open), the title screen opens by itself at the quest book, once per ending; between quests the board is
// not used, so a page opened or reloaded then goes to the title's menu instead (board/title.js shows the
// between-quests menu). A new quest started on another screen sends this one back to the title's menu. Not in phase "over" (no
// hero left on the board: all escaped or fallen): the quest is not ended yet, Claude still has to end it with its
// closing words and the ending scroll (Dave, 10 Dec 2026: the book opened the moment the last hero escaped).
function checkQuestBook() {
  if (!S) return;
  if (S.phase === "over") return;
  if (S.phase !== "armory") { starting = false; if (questBookOpen() && book && book.between) hooks.back(); return; }
  if (starting) return;
  const key = (S.note && S.note.kind === "ending" && S.note.id) || `q${S.quest}`;
  if (ui.title || peek() || !$("qnote").hidden || !$("cardView").hidden) return;
  if (shownFor === key) { showTitleMenu(); return; }                  // between quests: the title, never the board
  const old = shownFor === null && !(S.note && S.note.ts && Date.now() - S.note.ts < 600000);   // page opened later
  shownFor = key;
  if (old) showTitleMenu(); else showTitleBook();
}
// The ending scroll closes by a click; look again just after it has gone.
$("qnote").addEventListener("click", () => setTimeout(checkQuestBook, 400));

export { checkQuestBook, openQuestBook, openQuestBookInTitle, setTitleBook };
