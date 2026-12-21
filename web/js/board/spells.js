// board/spells.js: The spell picker: the caster's spell cards, then hero targets in the modal or monster targets on the board.
// Split out of the single board.js (issue #8); the modules share state through core.js.
import { $, esc, HERO_META, heroOpt, lastActError, MON_META, requestRender, S, send, spellSchoolsOf, theHero, ui } from "./core.js";
import { cardFace } from "./cards.js";

let spellPick = null;   // {caster, spell, msg}
function openSpells() {
  if (!S || !S.active) return;
  ui.spellTarget = null;
  spellPick = { caster: S.active, spell: null, msg: "" };
  renderSpells();
}
function closeSpells() { spellPick = null; $("spellModal").hidden = true; }
function cancelSpellTarget() {
  if (!ui.spellTarget) return;
  ui.spellTarget = null;
  requestRender();
}
function pickSpellTarget(targetId, kind = "monster") {
  if (!ui.spellTarget || ui.busy) return;
  if (ui.spellTarget.targetKind !== kind) return;
  ui.spellTarget.target = targetId;
  ui.spellTarget.msg = "";
  requestRender();
}
async function confirmSpellTarget() {
  const st = ui.spellTarget;
  if (!st || !st.target || ui.busy) return;
  const ok = await send("cast_spell", { hero: st.caster, spell: st.spell, target: st.target });
  if (ok) {
    ui.spellTarget = null;
    requestRender();
  } else if (ui.spellTarget) {
    ui.spellTarget.msg = lastActError || "Cannot target that monster.";
    requestRender();
  }
}
function renderSpells() {
  if (!spellPick) return;
  const id = spellPick.caster, hm = HERO_META[id], book = heroOpt(id).spells;
  const cardsHtml = spellSchoolsOf(id).map(sc => `<div class="sec">${esc(sc)}</div><div class="cardgrid">${book.filter(c => c.school === sc).map(c => {
    const n = c.name, cdLeft = c.cooldownLeft || 0, spent = cdLeft > 0;
    const stamp = spent ? `CD ${cdLeft}T` : "";
    const cdCap = c.cooldown ? `${n} (${c.cooldown}T)` : n;
    return `<div class="cardcell"><button type="button" class="card${spent ? " spent" : ""}${spellPick.spell === n ? " picked" : ""}" data-spell="${esc(n)}" ${spent ? "disabled" : ""} aria-label="${esc(n)}${spent ? ` (cooldown ${cdLeft} turns)` : ""}">${cardFace(n, "spells", stamp)}</button><div class="cap">${esc(cdCap)}</div></div>`;
  }).join("")}</div>`).join("");
  let targets = "";
  if (spellPick.spell) {
    const card = book.find(c => c.name === spellPick.spell) || {};
    const kind = card.target, desc = card.text || "";
    const tb = (label, data) => `<button type="button" class="tgt" ${data}>${esc(label)}</button>`;
    let opts = [];
    if (kind === "hero") opts = S.order.filter(h => S.heroes[h].alive).map(h => tb(HERO_META[h].label + (h === id ? " (yourself)" : ""), `data-target="${esc(h)}"`));
    if (kind === "monster" || kind === "any") opts = opts.concat(Object.values(S.monsters || {}).map(m => tb(`${m.name || MON_META[m.t][0]} (${m.id})`, `data-target="${esc(m.id)}"`)));
    if (kind === "any") opts = opts.concat(Object.entries(S.doors || {}).filter(([, v]) => v === "closed").map(([k]) => tb(`Open door ${k}`, `data-door="${esc(k)}"`)));
    // Shown above the cards, so the targets are on screen as soon as a spell is picked.
    targets = `<div class="spelltgt"><div class="sec">${esc(spellPick.spell)}</div><div class="muted">${esc(desc)}</div>
      <div class="tgts">${opts.join("") || '<span class="muted">Nothing to cast it on right now.</span>'}</div></div>`;
  }
  $("spellModalBody").innerHTML = `<div class="mhead"><div><h2><span style="width:16px;height:16px;border-radius:50%;background:${hm.color};flex:none"></span>${esc(theHero(id, true))} casts a spell</h2>
      <div class="sub">Costs 1 Action. Cooldowns tick down at turn start and reset to 0 out of combat.</div></div>
      <button type="button" class="x" data-act="close" aria-label="Close">&#x2715;</button></div>
    <div class="mbody">${targets}${spellPick.msg ? `<div class="spellmsg" role="alert">${esc(spellPick.msg)}</div>` : ""}${cardsHtml}</div>
    <div class="mfoot"><button type="button" data-act="close">Cancel</button></div>`;
  $("spellModal").hidden = false;
}
$("spellModalBody").addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b || b.disabled || !spellPick) return;
  if (b.dataset.act === "close") { closeSpells(); return; }
  if (b.dataset.spell) {
    const book = heroOpt(spellPick.caster).spells || [];
    const card = book.find(c => c.name === b.dataset.spell) || {};
    if (card.target === "monster" || card.target === "hero") {
      if (card.target === "monster" && !Object.keys(S.monsters || {}).length) {
        spellPick.spell = b.dataset.spell;
        spellPick.msg = "No revealed monsters on the board to target.";
        renderSpells();
        return;
      }
      if (card.target === "hero" && !S.order.some(h => S.heroes[h] && S.heroes[h].alive)) {
        spellPick.spell = b.dataset.spell;
        spellPick.msg = "No living heroes to target.";
        renderSpells();
        return;
      }
      const caster = spellPick.caster;
      closeSpells();
      ui.spellTarget = { caster, spell: b.dataset.spell, targetKind: card.target, desc: card.text || "", target: null, msg: "" };
      requestRender();
      return;
    }
    spellPick.spell = b.dataset.spell; spellPick.msg = ""; renderSpells(); return;
  }
  if (b.dataset.target || b.dataset.door) {
    const args = { hero: spellPick.caster, spell: spellPick.spell };
    if (b.dataset.target) args.target = b.dataset.target; else args.door = b.dataset.door;
    const ok = await send("cast_spell", args);
    if (ok) closeSpells(); else if (spellPick) { spellPick.msg = lastActError; renderSpells(); }
  }
});
$("spellModal").addEventListener("click", e => { if (e.target.id === "spellModal") closeSpells(); });

export { cancelSpellTarget, closeSpells, confirmSpellTarget, openSpells, pickSpellTarget, renderSpells, spellPick };
