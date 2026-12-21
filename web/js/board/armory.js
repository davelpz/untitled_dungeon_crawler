// board/armory.js: The armory between quests: buying and equipping.
// Split out of the single board.js (issue #8); the modules share state through core.js.
// It is a panel of the title screen (Dave, 11 Dec 2026: everything between quests lives on the title screen, the
// board is for playing a quest): board/title.js shows the panel and calls openArmory; leaving it calls closeArmory.
import { $, esc, HERO_META, hpOf, lastActError, maxHpOf, S, send, theHero, ui } from "./core.js";
import { cardThumb, showCard } from "./cards.js";
import { itemThumb } from "./hero.js";

// ---------- The armory (M7) ----------
// Between quests (game/state phase "armory") heroes spend their gold. The campaign document holds what each
// hero owns; the server checks gold, who may use what and one armor piece per slot (hqgm/rules/campaign.py).
// armoryHero: the hero whose purse and kit are shown; null opens on the party's first hero (any party, issue #66).
let armoryCards = null, armoryOpen = false, armoryHero = null, armoryMsg = "";
// Shop filters (Dave, 29 Nov 2026). They stay set while switching heroes and between visits to the armory.
let armoryKind = "all", armoryBuyable = false;
const ARMORY_KINDS = [["all", "All"], ["weapon", "Weapons"], ["defense", "Armor & Shields"], ["accessory", "Accessories"], ["potion", "Potions & Gear"]];
const ACTIVE_SLOTS = new Set(["mainHand", "offHand", "body", "accessory"]);
const ELEMENTAL_SCHOOLS = ["Fire", "Water", "Earth", "Air"];
function armoryKindOf(c) {
  if (c.slot === "mainHand" || c.slot === "weapon") return "weapon";
  if (c.slot === "body" || c.slot === "offHand") return "defense";
  if (c.slot === "accessory") return "accessory";
  return "potion";
}
function loadArmoryCards() {
  if (armoryCards) return Promise.resolve(armoryCards);
  return fetch("/api/armory").then(r => r.json()).then(c => (armoryCards = c));
}
async function openArmory(hero) {
  armoryOpen = true; if (hero) armoryHero = hero; if (!S.order.includes(armoryHero)) armoryHero = S.order[0]; armoryMsg = "";
  await loadArmoryCards(); renderArmory();
}
function closeArmory() { armoryOpen = false; }        // the title screen hides the panel
// Carried things that can be put on or taken up: armory weapons and armor (a fallen friend's, picked up),
// and the artifact weapons and armor. Potions, tool kits and rings work while carried.
const ARTIFACT_GEAR = new Set(["Borin's Armor", "Spirit Blade", "Orc's Bane", "Wizard's Staff", "Phantom Blade", "Fortune's Longsword", "Talisman of Lore", "Ring of Return"]);
function canEquip(name) {
  const plain = String(name).replace(/’/g, "'");
  if (ARTIFACT_GEAR.has(plain)) return true;
  const c = (armoryCards || []).find(x => x.name === name);
  return !!c && ACTIVE_SLOTS.has(c.slot);
}
function armoryStatCap(c) {
  const parts = [];
  if (c.accuracy) parts.push(`${c.accuracy > 0 ? "+" : ""}${c.accuracy} Acc`);
  if (c.power) parts.push(`+${c.power}d6 Pwr`);
  if (c.evasion) parts.push(`${c.evasion > 0 ? "+" : ""}${c.evasion} Eva`);
  if (c.armor) parts.push(`+${c.armor} Arm`);
  if (c.movement) parts.push(`${c.movement > 0 ? "+" : ""}${c.movement} Move`);
  if (c.twoHanded) parts.push("2H");
  if (c.ranged) parts.push(c.thrown ? "Thrown" : "Ranged");
  if (c.slot === "consumable") parts.push(c.actionCost === 0 ? "Free" : "1A");
  return parts.join(", ");
}
function renderArmory() {
  if (!armoryOpen || !armoryCards || !S) return;
  const h = S.heroes[armoryHero], hm = HERO_META[armoryHero];
  const ch = ((ui.campaignDoc || {}).heroes || {})[armoryHero] || {
    gold: h.gold || 0, slots: h.slots || { mainHand: h.weapon || null, offHand: null, body: null, accessory: null },
    backpack: (S.items || {})[armoryHero] || [], items: (S.items || {})[armoryHero] || [],
    talismanMode: h.talismanMode || "accuracy", spellSchools: h.spellSchools || hm.spellSchools || [],
  };
  const goldOf = id => (((ui.campaignDoc || {}).heroes || {})[id] || { gold: S.heroes[id].gold || 0 }).gold || 0;
  const pic = (id, big = false) => {
    const m = HERO_META[id];
    const inner = ui.portraits[id] ? `<img alt="" src="${ui.portraits[id]}">` : `<span class="init">${esc(m.init)}</span>`;
    return `<span class="ar-pt${big ? " big" : ""}" style="--c:${esc(m.color)}">${inner}</span>`;
  };
  const tabs = S.order.map(id => `<button type="button" class="ar-hero${id === armoryHero ? " on" : ""}" data-ahero="${id}"
      aria-pressed="${id === armoryHero}">${pic(id)}<span class="ar-who"><b>${esc(HERO_META[id].label)}</b>
      ${HERO_META[id].label !== HERO_META[id].type ? `<small>${esc(HERO_META[id].type)}</small>` : ""}</span><span class="ar-gold">${goldOf(id)}g</span></button>`).join("");
  const slots = ch.slots || h.slots || { mainHand: h.weapon || null, offHand: null, body: null, accessory: null };
  const slotDefs = [["mainHand", "Main Hand"], ["offHand", "Off-Hand"], ["body", "Body"], ["accessory", "Accessory"]];
  const equippedHtml = slotDefs.map(([slotKey, slotLabel]) => {
    const name = slots[slotKey];
    if (!name) return `<div class="cardcell"><div class="card empty-slot"><span class="card-ph">Empty</span></div><div class="cap">${slotLabel}</div></div>`;
    let extra = "";
    if (slotKey === "accessory" && name === "Arcane Talisman") {
      const mode = ch.talismanMode || h.talismanMode || "accuracy";
      extra = `<div class="itemacts">
        <button type="button" class="mini${mode === "accuracy" ? " on" : ""}" data-atalisman="accuracy">+1 Acc</button>
        <button type="button" class="mini${mode === "power" ? " on" : ""}" data-atalisman="power">+1d6 Pwr</button>
      </div>`;
    }
    return cardThumb(name, "armory", "", slotLabel, extra);
  }).join("");
  const bag = ch.backpack || ch.items || [];
  const carried = bag.map(it => itemThumb(it, canEquip(it)
      ? `<div class="itemacts"><button type="button" class="mini" data-equip="${esc(it)}">Equip</button></div>` : "")).join("");
  const ownedTools = new Set(bag.filter(x => x === "Toolkit"));
  const forSale = armoryCards.map(c => {
    const notMine = (c.notFor || []).includes(armoryHero), poor = (c.cost || 0) > ch.gold, dupTool = c.name === "Toolkit" && ownedTools.has("Toolkit");
    return { c, why: notMine ? `Not for ${theHero(armoryHero)}` : dupTool ? "Owned" : poor ? "Not enough gold" : "" };
  });
  const shown = forSale.filter(({ c, why }) => (armoryKind === "all" || armoryKindOf(c) === armoryKind) && !(armoryBuyable && why));
  const shop = shown.map(({ c, why }) => {
    const stat = armoryStatCap(c);
    return itemThumb(c.name, `<div class="cap">${esc(c.cost)}g${stat ? " · " + esc(stat) : ""}</div>
      <div class="itemacts"><button type="button" class="mini" data-buy="${esc(c.name)}" ${why ? "disabled" : ""} title="${esc(why)}">${why ? esc(why) : "Buy"}</button></div>`);
  }).join("");
  const filters = ARMORY_KINDS.map(([k, label]) => `<button type="button" class="chip school${k === armoryKind ? " on" : ""}" data-akind="${esc(k)}" aria-pressed="${k === armoryKind}">${esc(label)}</button>`).join("")
    + `<label class="abuy"><input type="checkbox" data-abuyable ${armoryBuyable ? "checked" : ""}> Only what ${esc(theHero(armoryHero))} can buy</label>`;
  const needSchools = hm.spellSchoolCount ?? (hm.spellSchools || []).length;
  const pickedSchools = ch.spellSchools || h.spellSchools || hm.spellSchools || [];
  const schoolPicker = needSchools > 0 ? `<div><div class="sec">Spell Schools (choose ${needSchools})</div>
    <div class="chips">${ELEMENTAL_SCHOOLS.map(sc => `<button type="button" class="chip school${pickedSchools.includes(sc) ? " on" : ""}" data-aschool="${esc(sc)}" aria-pressed="${pickedSchools.includes(sc)}">${esc(sc)}</button>`).join("")}</div></div>` : "";
  const hp = hpOf(h), maxHp = maxHpOf(h);
  const stats = [
    ["HP", `${maxHp || hp}`], ["Move", h.movement ?? h.move ?? 0], ["Acc", `+${h.accuracy ?? 0}`],
    ["Power", `${h.power ?? h.attack ?? 1}d6`], ["Evasion", h.evasion ?? 10], ["Armor", typeof h.armor === "number" ? h.armor : 0],
  ];
  $("armoryBody").innerHTML = `<div class="mhead"><div><h2>The Armory</h2>
      <div class="sub">Between quests. Equip up to 4 active slots (Main Hand, Off-Hand, Body, Accessory); spare gear and potions live in your Backpack.</div></div></div>
    <div class="mbody">
      <div class="ar-party">${tabs}</div>
      <div class="ar-head">${pic(armoryHero, true)}
        <div class="ar-title"><div class="ar-name">${esc(hm.label)}</div>
          <div class="ar-sub">${hm.label !== hm.type ? esc(hm.type) + " · " : ""}<span class="ar-gold">${goldOf(armoryHero)} gold to spend</span></div>
          <form class="arename" data-rename><input id="armoryName" maxlength="20" autocomplete="off"
            placeholder="${esc(hm.type)}" value="${esc(ch.name || "")}" aria-label="The ${esc(hm.type)}'s name (empty for none)">
            <button type="submit" class="mini">Rename</button><small class="muted">Empty: known as the ${esc(hm.type)}.</small></form></div></div>
      <div class="tiles tiles-6">${stats.map(([k, v]) => `<div class="tile"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("")}</div>
      ${armoryMsg ? `<div class="spellmsg" role="alert">${esc(armoryMsg)}</div>` : ""}
      <div><div class="sec">Active Equipment (4 Slots)</div><div class="cardgrid">${equippedHtml}</div></div>
      ${schoolPicker}
      <div><div class="sec">Backpack (${bag.length})</div><div class="cardgrid">${carried || '<span class="muted">Backpack is empty.</span>'}</div></div>
      <div><div class="sec">For sale (${ch.gold} gold)${shown.length < forSale.length ? ` · showing ${shown.length} of ${forSale.length}` : ""}</div>
        <div class="afilters">${filters}</div>
        <div class="cardgrid">${shop || '<span class="muted">Nothing here matches. Try another filter.</span>'}</div></div>
    </div>`;
}
$("armoryBody").addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b || b.disabled) return;
  if (b.dataset.card !== undefined) { showCard(b.dataset.card, b.dataset.deck || null, {}); return; }
  if (b.dataset.ahero) { armoryHero = b.dataset.ahero; armoryMsg = ""; renderArmory(); return; }
  if (b.dataset.akind) { armoryKind = b.dataset.akind; renderArmory(); return; }
  if (b.dataset.atalisman) {
    const ok = await send("set_talisman_mode", { hero: armoryHero, mode: b.dataset.atalisman });
    armoryMsg = ok ? "" : lastActError; renderArmory(); return;
  }
  if (b.dataset.aschool) {
    const hm = HERO_META[armoryHero], need = hm.spellSchoolCount ?? (hm.spellSchools || []).length;
    const ch = ((ui.campaignDoc || {}).heroes || {})[armoryHero] || {};
    const cur = [...(ch.spellSchools || S.heroes[armoryHero].spellSchools || hm.spellSchools || [])];
    const sc = b.dataset.aschool;
    let next;
    if (need === 1) {
      next = [sc];
    } else if (cur.includes(sc)) {
      const rest = ELEMENTAL_SCHOOLS.filter(x => !cur.includes(x));
      if (!rest.length) return;
      next = [...cur.filter(x => x !== sc), rest[0]];
    } else {
      next = [...cur.slice(1), sc];
    }
    const ok = await send("set_spell_schools", { hero: armoryHero, schools: next });
    armoryMsg = ok ? "" : lastActError; renderArmory(); return;
  }
  if (b.dataset.buy || b.dataset.equip) {
    const ok = await send(b.dataset.buy ? "buy" : "equip", { hero: armoryHero, item: b.dataset.buy || b.dataset.equip });
    armoryMsg = ok ? "" : lastActError; renderArmory();
  }
});
// Rename (issue #98): the campaign keeps the name, and game/state shows it at once (actions.rename_hero).
$("armoryBody").addEventListener("submit", async e => {
  if (!e.target.matches("[data-rename]")) return;
  e.preventDefault();
  const ok = await send("rename_hero", { hero: armoryHero, name: $("armoryName").value });
  armoryMsg = ok ? "" : lastActError; renderArmory();
});
$("armoryBody").addEventListener("change", e => {
  if (e.target.matches("[data-abuyable]")) { armoryBuyable = e.target.checked; renderArmory(); }
});

export { ARMORY_KINDS, armoryBuyable, armoryCards, armoryHero, armoryKind, armoryKindOf, armoryMsg, armoryOpen, ARTIFACT_GEAR, canEquip, closeArmory, loadArmoryCards, openArmory, renderArmory };
