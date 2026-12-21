// board/dying.js: the moment of death. When a hero falls and can still be saved, every board asks the players:
// one button for each way to save them, and "Let them fall". The server lists the ways (S.options.dying, from
// hqgm.rules.options.death_saves: a Potion of Healing, the hero's own healing spell, the Wizard's Water of
// Healing on an ally) with the action each one sends; the board decides nothing. Dave, 3 Dec 2026: the Wizard
// fell on Zargon's turn and nobody was offered his own Water of Healing.
// The popup waits for the fall to finish playing (the battle panel, the toast), and stays until someone picks.
import { $, esc, S, send, T, theHero } from "./core.js";
import { fxBusy, fxQ } from "./fx.js";

let shownFor = null, waitTimer = null, sending = false;

function current() {
  return ((S && S.options && S.options.dying) || [])[0] || null;
}

function checkDying() {
  const d = current();
  if (!d) { hideDying(); return; }
  if (fxBusy || fxQ.length) {                 // let the attack and the fall play out first
    clearTimeout(waitTimer);
    waitTimer = setTimeout(checkDying, T(400));
    return;
  }
  const key = d.hero + "|" + d.choices.map(c => c.label).join("|");
  if (shownFor === key && !$("dyingModal").hidden) return;
  shownFor = key;
  // "Borin" or "the Dwarf" (issue #126: a named hero was "The Borin").
  $("dyingModalBody").innerHTML = `
    <div class="mhead"><div><h2 id="dyingTitle">${esc(theHero(d.hero, true))} has fallen!</h2>
      <div class="sub">This is the moment of death. Save them now, or they stay fallen for the rest of the quest.</div></div></div>
    <div class="mbody"><div class="choices">
      ${d.choices.map((c, i) => `<button type="button" class="brass wide" data-save="${i}">${esc(c.label)}</button>`).join("")}
      <button type="button" class="wide letfall" data-letfall="1">Let ${esc(theHero(d.hero))} fall</button>
    </div></div>`;
  $("dyingModal").hidden = false;
}

function hideDying() {
  clearTimeout(waitTimer);
  shownFor = null;
  $("dyingModal").hidden = true;
}

$("dyingModalBody").addEventListener("click", async e => {
  const d = current();
  const b = e.target.closest("button");
  if (!d || !b || sending) return;
  sending = true;
  $("dyingModalBody").querySelectorAll("button").forEach(x => { x.disabled = true; });
  try {
    if (b.dataset.letfall) await send("let_fall", { hero: d.hero });
    else { const c = d.choices[Number(b.dataset.save)]; if (c) await send(c.action, c.args); }
  } finally {
    sending = false;
    shownFor = null;                          // redraw: the next dying hero, or close
    checkDying();
  }
});

export { checkDying };
