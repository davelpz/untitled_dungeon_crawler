// board/cards.js: Cards (full-size view, thumbnails, the reveal flip), the quest note scroll and the deck.
// Split out of the single board.js (issue #8); the modules share state through core.js.
import { $, esc, HERO_META, S, T } from "./core.js";
import { CARD_ALIAS, CARD_DECKS, CARD_INDEX, cardSlug, cardSrc } from "./cardfiles.js";
import { say, startReading, stopReading, voiceOn } from "./voice.js";
import { sfx } from "./sfx.js";

// ---------- Cards ----------
// Which picture shows a card (cardSrc, cardSlug, the deck index) is board/cardfiles.js, shared with the phone page.
function cardFace(name, deck, stamp) {
  const src = cardSrc(name, deck);
  return (src ? `<img src="${src}" alt="${esc(name)}" draggable="false">` : `<span class="card-ph">${esc(name)}</span>`) + (stamp ? `<span class="stamp">${esc(stamp)}</span>` : "");
}
// ``extra``: markup under the card (a weapon's Give button and its picker, hero.js).
function cardThumb(name, deck, stamp, cap, extra = "") {
  return `<div class="cardcell"><button type="button" class="card${stamp ? " spent" : ""}" data-card="${esc(name)}" data-deck="${esc(deck || "")}" data-stamp="${esc(stamp || "")}" aria-label="${esc(name)}${stamp ? ` (${esc(stamp.toLowerCase())})` : ""}: show full size">${cardFace(name, deck, stamp)}</button>${cap ? `<div class="cap">${esc(cap)}</div>` : ""}${extra}</div>`;
}
// One viewer for both zoom (instant) and reveal (card back first, then flips, auto-closes).
let cvTimer = null, cvFlipTimer = null, cvSeq = 0;
function showCard(name, deck, opt = {}) {
  const v = $("cardView"), flip = $("cvFlip"), front = $("cvFront"), timer = $("cvTimer"), seq = ++cvSeq;
  clearTimeout(cvTimer); clearTimeout(cvFlipTimer);
  $("cvCaption").textContent = opt.caption || "";
  front.innerHTML = cardFace(name, deck, opt.stamp);
  flip.style.transition = "none"; flip.classList.toggle("front-up", !opt.reveal); void flip.offsetWidth; flip.style.transition = "";
  v.setAttribute("aria-label", name);
  v.hidden = false; requestAnimationFrame(() => v.classList.add("open"));
  timer.hidden = !opt.autoMs; timer.classList.remove("run");
  if (opt.reveal) {
    const img = front.querySelector("img");
    const go = () => { if (seq !== cvSeq) return; cvFlipTimer = setTimeout(() => flip.classList.add("front-up"), T(550)); };
    (img && img.decode ? img.decode().catch(() => {}) : Promise.resolve()).then(go);
  }
  if (opt.autoMs) {
    timer.querySelector("span").style.animationDuration = T(opt.autoMs) + "ms"; void timer.offsetWidth; timer.classList.add("run");
    cvTimer = setTimeout(closeCard, T(opt.autoMs));
  }
}
function closeCard() {
  const v = $("cardView"); if (v.hidden) return;
  clearTimeout(cvTimer); clearTimeout(cvFlipTimer); cvSeq++;
  v.classList.remove("open"); setTimeout(() => { if (!v.classList.contains("open")) v.hidden = true; }, 300);
}
$("cardView").addEventListener("click", closeCard);
// Zargon writes state.reveal = { id, card, deck, hero?, caption?, ts }. Each new id plays once on every open board.
let lastRevealId;
function revealCaption(r) { return r.caption || (r.hero && HERO_META[r.hero] ? `${HERO_META[r.hero].label}: ${r.card}` : r.card); }
// ---------- Quest note scroll ----------
// state.note = { id, title, text, gold?, hero?, ts }. Every open board unrolls a new id once. kind "ending" (the
// quest is over, hqgm.rules.campaign.ending_note) adds eyebrow (the outcome) and lines (rewards, the fallen). kind
// "answer" (hqgm.rules.ask) is Zargon's answer to a question, under the question.
let lastNoteId, qnTimer = null;
function checkNote() {
  const n = S && S.note;
  $("lastNoteBtn").hidden = !(n && n.text);
  $("questBtn").hidden = !questScroll();
  if (!n || !n.id || !n.text) return;
  const first = lastNoteId === undefined;
  if (n.id === lastNoteId) return;
  lastNoteId = n.id;
  if (Date.now() - (n.ts || 0) > (first ? 45000 : 120000)) return;
  showNote(n, true);
}
function showNote(n, auto) {
  const v = $("qnote");
  // kind "quest": the parchment text the Quest Book says to read aloud at the start; kind "ending": the scroll
  // when the quest is over. Both are long, so they stay up until clicked instead of closing by themselves, and
  // the voice reads them.
  const quest = n.kind === "quest" || n.kind === "ending";
  v.classList.toggle("parchment", quest);
  v.classList.toggle("ending", n.kind === "ending");
  v.classList.toggle("answer", n.kind === "answer");
  $("qnEye").textContent = n.eyebrow || (quest ? "Read aloud to all players" : n.hero && HERO_META[n.hero] ? `${HERO_META[n.hero].label} searches` : "Quest note");
  $("qnTitle").textContent = n.title || "";
  $("qnText").textContent = n.text || "";
  $("qnLines").replaceChildren(...(n.lines || []).map(t => { const li = document.createElement("li"); li.textContent = t; return li; }));
  $("qnGold").textContent = n.gold ? `+${n.gold} gold` : "";
  v.classList.remove("open"); v.hidden = false; void v.offsetWidth; v.classList.add("open");
  clearTimeout(qnTimer); if (auto && !quest && n.kind !== "answer") qnTimer = setTimeout(closeNote, T(9000));
  if (auto && n.kind === "trap") sfx("trap");
  stopReading();
  if (quest && voiceOn) startReading();
  // A trap scroll is read whole (Dave, 9 Dec 2026): the title alone ("A pit!") did not say who fell in.
  else if (auto && n.kind === "trap") say(`${n.title} ${n.text}`);
}
function closeNote() { clearTimeout(qnTimer); stopReading(); const v = $("qnote"); v.classList.remove("open"); setTimeout(() => { if (!v.classList.contains("open")) v.hidden = true; }, T(260)); }

// ---------- Read aloud ----------
// The story voice (voice.js: the server's Kokoro voice, or the browser's own when the server has none) reads
// the quest's story; nothing leaves the machine. With the Voice toggle on the story is read
// whenever its scroll opens: at the start of a quest and from the Quest button. Closing the scroll or
// turning the voice off stops it. Browsers only allow speech after a click on the page, so on a board
// just opened the start-of-quest reading is silent; the Quest button reads it again (Dave, 29 Nov 2026:
// no separate Read aloud button).

$("qnote").addEventListener("click", closeNote);
$("lastNoteBtn").addEventListener("click", () => { const n = S && S.note; if (n && n.text) showNote(n, false); });
// The quest's story, any time: from the public board info (game/state.board.parchment).
function questScroll() {
  const b = S && S.board;
  return b && b.parchment ? { kind: "quest", title: `Quest ${b.quest}: ${b.name}`, text: b.parchment } : null;
}
$("questBtn").addEventListener("click", () => { const n = questScroll(); if (n) showNote(n, false); });
function checkReveal() {
  const r = S && S.reveal;
  $("lastCardBtn").hidden = !(r && r.card);
  if (!r || !r.card || !r.id) return;
  const first = lastRevealId === undefined;
  if (r.id === lastRevealId) return;
  lastRevealId = r.id;
  if (first && !(r.ts && Date.now() - r.ts < 45000)) return;   // don't replay an old reveal on page load
  playReveal(r.card, r.deck, revealCaption(r));
}
// How long a revealed card stays up before it closes by itself (a player may click it away sooner). An object, so the
// browser tests can keep a card up until they click it (issue #159: on a busy machine the 13 seconds ran out while a
// test still checked what the board held back behind the card).
const REVEAL = { ms: 12000 };
// Two sources can announce the same card (state.reveal and a new treasure draw in zargon/deck). Play it once;
// if the second source arrives while the card is up, only take its caption.
let lastPlayed = { card: null, at: 0 };
function playReveal(card, deck, caption) {
  if (lastPlayed.card === card && Date.now() - lastPlayed.at < 20000) {
    if (caption && !$("cardView").hidden) $("cvCaption").textContent = caption;
    return;
  }
  lastPlayed = { card, at: Date.now() };
  showCard(card, deck, { reveal: true, caption, autoMs: REVEAL.ms });
  if (card === "Wandering Monster") say("A wandering monster!");
}
// Treasure draws reveal themselves: every new entry in zargon/deck.drawn flips up, even if Zargon wrote no reveal.
let deckSeen;
function onDeck(d) {
  const drawn = (d && d.drawn) || [];
  if (deckSeen === undefined || drawn.length < deckSeen) { deckSeen = drawn.length; return; }   // first load or deck reset
  if (drawn.length === deckSeen) return;
  const last = drawn[drawn.length - 1]; deckSeen = drawn.length;
  if (!last || !last.card) return;
  const who = HERO_META[last.hero] ? HERO_META[last.hero].label : "A hero";
  playReveal(last.card, "treasure", `${who} draws a treasure card`);
}
$("lastCardBtn").addEventListener("click", () => { const r = S && S.reveal; if (r && r.card) showCard(r.card, r.deck, { caption: revealCaption(r) }); });

export { CARD_ALIAS, CARD_DECKS, CARD_INDEX, cardFace, cardSlug, cardSrc, cardThumb, checkNote, checkReveal, closeCard, closeNote, cvFlipTimer, cvSeq, cvTimer, deckSeen, lastNoteId, lastPlayed, lastRevealId, onDeck, playReveal, qnTimer, questScroll, REVEAL, revealCaption, showCard, showNote };
