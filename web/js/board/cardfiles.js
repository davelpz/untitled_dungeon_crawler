// board/cardfiles.js: which picture shows a card. Split out of cards.js (issue #106) so the phone page
// (web/js/phone/) finds the same card pictures without loading the board's card viewer, voice and sounds.
//
// What it owns: the index of card pictures and the name -> file lookup. It does not draw anything.
import { CARD_FILES } from "./core.js";

// Files live beside the page at cards/<deck>/<slug>-<year>[-n].svg. When a card exists in several printings, the earliest year wins.
// The list of files comes from the server with the roster (CARD_FILES in core.js, /api/roster "cardFiles": the card
// pictures of the open campaign's sets, issue #66); the index is built from it on first use.
const CARD_DECKS = ["artifacts", "armory", "treasure", "spells", "abilities", "dreadSpells"];
const CARD_INDEX = {};
let indexedFiles = 0;
function indexCards() {
  if (indexedFiles === CARD_FILES.length) return;
  indexedFiles = CARD_FILES.length;
  CARD_FILES.forEach(f => {
    const [deck, file] = f.split("/"), m = file.match(/^(.*)-(\d{4})(?:-(\d+))?$/); if (!m) return;
    const k = `${deck}/${m[1]}${m[3] ? "#" + m[3] : ""}`, year = +m[2];
    if (!CARD_INDEX[k] || year < CARD_INDEX[k].year) CARD_INDEX[k] = { src: `cards/${f}.svg`, year };
  });
}
const CARD_ALIAS = {
  "hazard! (pit)": "treasure/hazard",
  "hazard! (arrow)": "treasure/hazard#2",
  "hazard!": "treasure/hazard",
  "gold coins (15)": "treasure/gold-coins",
  "gold coins (25)": "treasure/gold-coins#2",
  "gold coins": "treasure/gold-coins",
  "chain mail": "armory/chainmail",
  "tool kit": "armory/toolkit",
};
function cardSlug(n) { return String(n).toLowerCase().replace(/\(.*?\)/g, "").replace(/[’'!]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, ""); }
function cardSrc(name, deck) {
  if (!name) return null;
  indexCards();
  const a = CARD_ALIAS[String(name).toLowerCase().trim()]; if (a && CARD_INDEX[a]) return CARD_INDEX[a].src;
  const s = cardSlug(name);
  for (const d of deck ? [deck, ...CARD_DECKS] : CARD_DECKS) if (CARD_INDEX[`${d}/${s}`]) return CARD_INDEX[`${d}/${s}`].src;
  return null;
}

export { CARD_ALIAS, CARD_DECKS, CARD_INDEX, cardSlug, cardSrc };
