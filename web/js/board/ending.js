// board/ending.js: End the quest (issue #105, step 3): the button's action, and the question that goes with it when a
// hero fell: who carries their things home?
//
// The server says what there is to decide (S.options.ending, hqgm/rules/ending.py view()): `fallen` lists each fallen
// hero with the survivors who could carry their things, and `ask` is true when that choice is all that keeps the
// quest from ending by itself, so the box opens without a click. With nothing to decide the button ends the quest at
// once. What it does not own: the ending itself (hqgm/auto_zargon.py) or its scroll (board/cards.js, kind "ending").
import { $, esc, S, send, T, theHero, ui } from "./core.js";
import { fxBusy, fxQ } from "./fx.js";

let askedFor = null, waitTimer = null;

const ending = () => (S && S.options && S.options.ending) || null;

// After every render: open the box by itself, once for each set of fallen heroes, when the last fight has played.
function checkEnding() {
  const e = ending();
  if (!e || e.soon) { clearTimeout(waitTimer); $("endModal").hidden = true; if (!e) askedFor = null; return; }
  if (!e.ask) return;
  if (fxBusy || fxQ.length) { clearTimeout(waitTimer); waitTimer = setTimeout(checkEnding, T(400)); return; }
  const key = e.fallen.map(f => f.hero).join();
  if (key === askedFor) return;
  askedFor = key;
  openEnding();
}

function endQuest() {
  const e = ending();
  if (!e || e.soon || ui.busy) return;
  if (e.fallen.length) openEnding(); else send("end_quest", { give: {} });
}

function openEnding() {
  const e = ending();
  $("endModalBody").innerHTML = `
    <div class="mhead"><div><h2 id="endTitle">End the quest</h2>
      <div class="sub">A hero who was in the same room may carry a fallen friend's things home. Otherwise the monsters take them.</div></div></div>
    <form class="mbody" id="endForm">
      ${e.fallen.map(f => `<label class="end-row"><span>${esc(theHero(f.hero, true))} fell. Their things go to</span>
        <select data-fallen="${esc(f.hero)}" required><option value="">Choose…</option>
          ${f.heirs.map(h => `<option value="${esc(h)}">${esc(theHero(h))}</option>`).join("")}<option value="-">the monsters</option></select></label>`).join("")}
      <div class="ask-btns"><button type="button" id="endCancel">Not yet</button><button type="submit" class="primary" id="endGo">End the quest</button></div>
    </form>`;
  const picks = () => /** @type {HTMLSelectElement[]} */ ([...$("endModalBody").querySelectorAll("select")]);
  const go = /** @type {HTMLButtonElement} */ ($("endGo"));
  const mark = () => { go.disabled = picks().some(p => !p.value); };
  mark();
  $("endForm").addEventListener("change", mark);
  $("endForm").addEventListener("submit", ev => {
    ev.preventDefault();
    const give = Object.fromEntries(picks().map(p => [p.dataset.fallen, p.value === "-" ? null : p.value]));
    closeEnding();
    send("end_quest", { give });
  });
  $("endCancel").addEventListener("click", closeEnding);
  $("endModal").hidden = false;
}

function closeEnding() { $("endModal").hidden = true; }
$("endModal").addEventListener("click", e => { if (e.target.id === "endModal") closeEnding(); });

export { checkEnding, closeEnding, endQuest };
