// board/hero.js: The hero popup: stats, equipment, items (use and give) and spell cards.
// Split out of the single board.js (issue #8); the modules share state through core.js.
import { $, esc, fxChips, HERO_META, heroOpt, hpOf, lastActError, maxHpOf, MON_META, S, send, spellSchoolsOf, theHero } from "./core.js";
import { cardFace, cardThumb, showCard } from "./cards.js";

let openHeroId = null;
// A hero's spell cards (name, school, target, text, used) come with the options: heroOpt(id).spells.
let openSchool = null;

let lastHeroHtml = "";
function openHero(id) {
  const h = S.heroes[id], hm = HERO_META[id]; if (!h) return;
  if (openHeroId !== id) openSchool = null;
  openHeroId = id;
  const items = (S.items||{})[id] || [], usedItems = (S.itemsUsed||{})[id] || [];
  const schools = spellSchoolsOf(id);
  const book = heroOpt(id).spells || [];
  const abilities = heroOpt(id).abilities || [];
  const readyIn = sc => book.filter(c => c.school === sc && !(c.cooldownLeft > 0 || c.used)).length;
  const totalReady = schools.reduce((a, sc) => a + readyIn(sc), 0);
  if (schools.length && !schools.includes(openSchool)) openSchool = schools.find(sc => readyIn(sc) > 0) || schools[0];
  const tile = (k, v, color) => `<div class="tile"><div class="k" style="${color ? `color:${color}` : ""}">${k}</div><div class="v">${v}</div></div>`;
  const hp = hpOf(h), maxHp = maxHpOf(h);
  const move = h.movement ?? h.move ?? 0;
  const acc = h.accuracy ?? 0;
  const pwr = h.power ?? h.attack ?? 1;
  const eva = h.evasion ?? 10;
  const arm = typeof h.armor === "number" ? h.armor : 0;
  const slots = h.slots || { mainHand: h.weapon || null, offHand: null, body: null, accessory: null };
  const thrown = new Set(h.thrownWeapons || []);
  const mine = S.phase === "heroes" && S.active === id && !(S.pending || []).length;
  const canSwap = mine && ((S.turn && S.turn.actionsLeft) ?? 0) > 0 && !h.taken;
  const others = S.order.filter(o => o !== id && S.heroes[o].alive);
  const slotDefs = [["mainHand", "Main Hand"], ["offHand", "Off-Hand"], ["body", "Body"], ["accessory", "Accessory"]];
  const equip = slotDefs.map(([slotKey, slotLabel]) => {
    const name = slots[slotKey];
    if (!name) return `<div class="cardcell"><div class="card empty-slot"><span class="card-ph">Empty</span></div><div class="cap">${slotLabel}</div></div>`;
    const acts = [];
    if (canSwap) acts.push(`<button type="button" class="mini" data-unequip="${slotKey}">Unequip (1A)</button>`);
    if (mine && others.length && !h.taken) acts.push(`<button type="button" class="mini" data-givew="${slotKey}" data-weapon="${esc(name)}">Give</button>`);
    if (slotKey === "accessory" && name === "Arcane Talisman") {
      const mode = h.talismanMode || "accuracy";
      acts.push(`<button type="button" class="mini${mode === "accuracy" ? " on" : ""}" data-talisman="accuracy" title="+1 Accuracy to spells">+1 Acc</button>`);
      acts.push(`<button type="button" class="mini${mode === "power" ? " on" : ""}" data-talisman="power" title="+1d6 Power to spells">+1d6 Pwr</button>`);
    }
    let pick = "";
    if (itemPick && itemPick.hero === id && itemPick.widx === slotKey)
      pick = `<div class="itempick">${others.map(o => `<button type="button" class="tgt" data-pick="${esc(o)}">${esc(HERO_META[o].label)}</button>`).join("")}</div>`;
    const stamp = thrown.has(name) ? "Thrown" : "";
    return cardThumb(name, "armory", stamp, slotLabel, (acts.length ? `<div class="itemacts">${acts.join("")}</div>` : "") + pick);
  });
  // Quest 6: the hero's own kit is locked away (h.taken) until they collect it; shown stamped, not usable.
  const kit = h.taken || null;
  const takenSlots = kit && kit.slots ? Object.values(kit.slots).filter(Boolean) : [];
  const takenCards = kit ? [...takenSlots.map(w => cardThumb(w, "armory", "Taken", "Equipped")),
    ...(kit.weapons || []).map(w => cardThumb(w, "armory", "Taken", "Weapon")),
    ...(kit.items || []).map(it => cardThumb(it, null, "Taken"))] : [];
  const bag = itemCells(id, items, false).concat(usedItems.map(it => cardThumb(it, null, "Used")));
  const abilitiesHtml = abilities.length ? `<div><div class="sec">Hero Abilities</div><div class="ablist">${abilities.map(ab => {
    const cd = ab.cooldownLeft > 0;
    const badge = ab.passive ? "Passive" : ab.trigger ? "Trigger" : ab.cooldown ? (cd ? `CD ${ab.cooldownLeft}T` : `Ready · CD ${ab.cooldown}T`) : "1 Action";
    return `<div class="abcard${cd ? " on-cd" : ""}"><div class="abhead"><b>${esc(ab.name)}</b><span class="fxchip${cd ? " bad" : ""}">${esc(badge)}</span></div><div class="abtxt">${esc(ab.text || "")}</div></div>`;
  }).join("")}</div></div>` : "";
  const html = `
    <div class="mhead"><div><h2 id="heroModalTitle"><span style="width:16px;height:16px;border-radius:50%;background:${hm.color};flex:none"></span>${esc(hm.label)}${h.name ? ` <small class="htype">${esc(hm.type)}</small>` : ""}${h.alive ? "" : h.escaped ? " (escaped)" : " (fallen)"}</h2>
      <div class="sub">${(h.titles || []).length ? `<b class="htitle">${esc(h.titles.join(", "))}</b> · ` : ""}${hm.role || ""} · Move ${move}</div></div>
      <button type="button" class="x" data-act="close" aria-label="Close">&#x2715;</button></div>
    <div class="mbody">
      <div class="tiles tiles-6">${tile("HP", `${hp} / ${maxHp}`, "#7fc47a")}${tile("Move", move)}${tile("Accuracy", `+${acc}`)}${tile("Power", `${pwr}d6`, "#e6a95c")}${tile("Evasion", eva, "#86a3e0")}${tile("Armor", arm)}</div>
      ${fxChips(h)}
      <div class="gold-row"><div style="display:flex;align-items:center;gap:10px"><span class="coin">G</span><div><div class="lab">Gold Coins</div><div class="amt">${h.gold || 0}g</div></div></div>
        <div class="adj"><button type="button" class="minus" data-act="body-" ${hp <= 0 ? "disabled" : ""}>&minus;1 HP</button><button type="button" class="plus" data-act="body+" ${hp >= maxHp ? "disabled" : ""}>+1 HP</button></div></div>
      <div><div class="sec">Active Equipment (4 Slots)</div><div class="cardgrid">${equip.join("")}</div></div>
      ${kit ? `<div><div class="sec">Taken from them</div><div class="muted">No weapons, armor, items or spells until ${esc(theHero(id))} collects this equipment.</div>${takenCards.length ? `<div class="cardgrid">${takenCards.join("")}</div>` : ""}</div>` : ""}
      <div><div class="sec">Backpack (${items.length})</div>${bag.length ? `<div class="cardgrid">${bag.join("")}</div>` : `<div class="muted">Backpack is empty. Potions, loot, and spare gear show up here.</div>`}
        ${itemMsg ? `<div class="spellmsg" role="alert">${esc(itemMsg)}</div>` : ""}</div>
      ${abilitiesHtml}
      ${schools.length ? `<div><div class="sec">Spells (${totalReady}/${book.length} ready${kit ? ", none can be cast yet" : ""})</div>
        ${schools.length > 1 ? `<div class="chips" style="margin-bottom:12px">${schools.map(sc => `<button type="button" class="chip school${openSchool === sc ? " on" : ""}" data-school="${sc}" aria-pressed="${openSchool === sc}">${sc} (${readyIn(sc)})</button>`).join("")}</div>` : ""}
        <div class="cardgrid">${book.filter(c => c.school === openSchool).map(c => {
          const cd = c.cooldownLeft || 0;
          const stamp = cd > 0 ? `CD ${cd}T` : (c.used ? "CD" : "");
          return cardThumb(c.name, "spells", stamp, c.cooldown ? `CD ${c.cooldown}T` : "");
        }).join("")}</div></div>` : ""}
    </div>
    <div class="mfoot"><button type="button" data-act="close">Done</button></div>`;
  if (html !== lastHeroHtml || $("heroModal").hidden) { $("heroModalBody").innerHTML = html; lastHeroHtml = html; }
  $("heroModal").hidden = false;
}
$("heroModalBody").addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b || b.disabled || !openHeroId) return;
  const id = openHeroId;
  if (b.dataset.card !== undefined) { showCard(b.dataset.card, b.dataset.deck || null, { stamp: b.dataset.stamp || "" }); return; }
  if (b.dataset.school) { openSchool = b.dataset.school; openHero(id); return; }
  if (b.dataset.unequip) {
    itemMsg = (await send("unequip_gear", { hero: id, slot: b.dataset.unequip })) ? "" : lastActError;
    if (openHeroId) openHero(openHeroId);
    return;
  }
  if (b.dataset.talisman) {
    itemMsg = (await send("set_talisman_mode", { hero: id, mode: b.dataset.talisman })) ? "" : lastActError;
    if (openHeroId) openHero(openHeroId);
    return;
  }
  if (b.dataset.use !== undefined || b.dataset.wear !== undefined || b.dataset.give !== undefined
      || b.dataset.givew !== undefined || b.dataset.pick !== undefined) { itemClick(id, b); return; }
  const act = b.dataset.act;
  if (act === "close") closeHero();
  else if (act === "body-") adjustBody(id, -1);
  else if (act === "body+") adjustBody(id, 1);
});
function adjustBody(id, d) { return send("adjust_hp", { hero: id, delta: d }); }   // a hand fix, any time
function closeHero() { openHeroId = null; openSchool = null; itemPick = null; itemMsg = ""; lastHeroHtml = ""; $("heroModal").hidden = true; }



// ---------- Items in the hero popup (M6) ----------
// Potions and usable artifacts get a Use button (any time; Holy Water and Heroic Brew on the hero's own turn),
// and on the holder's turn a Give button. Items that need a target ask for it inline.
// heroOpt(id).items[i] = {name, use, target}: whether the card can be used, and what it asks for first.
// itemPick = {hero, idx, mode: "use" | "give"} for an item, or {hero, widx, weapon, mode: "give"} for a weapon.
let itemPick = null, itemMsg = "";
// A weapon's Give button, on the holder's own turn, like an item's (give_item takes weapons too since Dave's
// 12 Dec 2026 request: the Barbarian found the Wizard's Staff and could not pass it on). ``i`` is its place in
// the popup's weapon list, so only that card opens the picker when a hero carries two of the same weapon.
function weaponGive(id, w, i) {
  const mine = S.phase === "heroes" && S.active === id && !(S.pending || []).length;
  const others = S.order.filter(o => o !== id && S.heroes[o].alive);
  if (!mine || !others.length) return "";
  let out = `<div class="itemacts"><button type="button" class="mini" data-givew="${i}" data-weapon="${esc(w)}">Give</button></div>`;
  if (itemPick && itemPick.hero === id && itemPick.widx === i)
    out += `<div class="itempick">${others.map(o => `<button type="button" class="tgt" data-pick="${esc(o)}">${esc(HERO_META[o].label)}</button>`).join("")}</div>`;
  return out;
}
function itemThumb(name, extra, cap) {
  return `<div class="cardcell"><button type="button" class="card" data-card="${esc(name)}" data-deck="" data-stamp="" aria-label="${esc(name)}: show full size">${cardFace(name, null, "")}</button>${cap ? `<div class="cap">${esc(cap)}</div>` : ""}${extra || ""}</div>`;
}
// The cells for the hero's items that are worn (worn = true, shown with the equipment) or carried (false).
// Each keeps its index in S.items, which Use, Give and the target picker go by.
function itemCells(id, items, worn) {
  const mine = S.phase === "heroes" && S.active === id && !(S.pending || []).length;
  const others = S.order.filter(o => o !== id && S.heroes[o].alive), io = heroOpt(id).items;
  return items.map((it, i) => {
    const acts = [], opt = io[i] || {};
    if (!!opt.worn !== worn) return "";
    if (opt.use) acts.push(`<button type="button" class="mini" data-use="${i}">Use${opt.actionCost === 0 ? " (Free)" : " (1A)"}</button>`);
    if (mine && (opt.equip || opt.wear)) acts.push(`<button type="button" class="mini" data-wear="${i}">Equip (1A)</button>`);
    if (mine && others.length) acts.push(`<button type="button" class="mini" data-give="${i}">Give</button>`);
    let pick = "";
    if (itemPick && itemPick.hero === id && itemPick.idx === i) {
      let opts = [];
      if (itemPick.mode === "give") opts = others.map(o => [o, HERO_META[o].label]);
      else if (opt.target === "monster") opts = Object.values(S.monsters || {}).map(m => [m.id, `${m.name || MON_META[m.t][0]} (${m.id})`]);
      else if (opt.target === "fallen") opts = S.order.filter(o => !S.heroes[o].alive && !S.heroes[o].escaped).map(o => [o, HERO_META[o].label]);
      pick = `<div class="itempick">${opts.map(([v, l]) => `<button type="button" class="tgt" data-pick="${esc(v)}">${esc(l)}</button>`).join("") || '<span class="muted">No one to choose.</span>'}</div>`;
    }
    return itemThumb(it, (acts.length ? `<div class="itemacts">${acts.join("")}</div>` : "") + pick, worn ? "Worn" : "");
  }).filter(Boolean);
}
async function itemClick(id, b) {
  const items = (S.items || {})[id] || [];
  if (b.dataset.use !== undefined) {
    const i = +b.dataset.use, it = items[i];
    if ((heroOpt(id).items[i] || {}).target) { itemPick = { hero: id, idx: i, mode: "use" }; itemMsg = ""; openHero(id); return; }
    itemMsg = (await send("use_item", { hero: id, item: it })) ? "" : lastActError;
  } else if (b.dataset.wear !== undefined) {
    itemMsg = (await send("equip_gear", { hero: id, item: items[+b.dataset.wear] })) ? "" : lastActError;
  } else if (b.dataset.give !== undefined) {
    itemPick = { hero: id, idx: +b.dataset.give, mode: "give" }; itemMsg = ""; openHero(id); return;
  } else if (b.dataset.givew !== undefined) {
    itemPick = { hero: id, widx: b.dataset.givew, weapon: b.dataset.weapon, mode: "give" }; itemMsg = ""; openHero(id); return;
  } else if (b.dataset.pick !== undefined && itemPick) {
    const it = itemPick.weapon || items[itemPick.idx], ok = itemPick.mode === "give"
      ? await send("give_item", { hero: id, item: it, to: b.dataset.pick })
      : await send("use_item", { hero: id, item: it, target: b.dataset.pick });
    itemMsg = ok ? "" : lastActError;
  }
  itemPick = null;
  if (openHeroId) openHero(openHeroId);
}

$("heroModal").addEventListener("click", e => { if (e.target.id === "heroModal") closeHero(); });

export { adjustBody, closeHero, itemCells, itemClick, itemMsg, itemPick, itemThumb, lastHeroHtml, openHero, openHeroId, openSchool };
