// phone/turn.js: My turn on the phone (issue #106, step 2): the turn's buttons, in the look of the approved "My turn"
// and "Attack" mockups. Roll to move, then one action: attack, cast a spell, search, disarm; any time: use an item,
// ask Zargon, end the turn. Walking is still done on the big screen (the phone's map is step 3).
//
// What it owns: the markup of the turn screen and of the sheets that slide up over it (pick a monster and a weapon,
// a spell and its target, an item, a search, a question for Zargon, a fallen hero's last chance). What it does not:
// send anything or keep any state (main.js does both, from data-act on the buttons), or decide what is allowed. Every
// button comes from S.options (hqgm/rules/options.py: turn, heroes, dying), the same list the big screen draws its
// buttons from; the server checks again when the intent arrives.
import { allyMeta, esc, escortedBy, HERO_META, heroOpt, MON_META, S, theHero, TOPT, TRAP_NAME } from "../board/core.js";
import { cap, EQUIP_SLOTS, figureStats } from "../shared.js";
import { hearts, heroArt, icon, medal, monsterArt, zargonArt } from "./art.js";
import { attackTitle } from "./attack.js";
import { theMonster } from "./defend.js";
import { cardImg, cardStrip, fxChips, heroCards, heroTabs } from "./screens.js";

const RED = "#e04a4a";
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const SEARCH = [
  { kind: "treasure", label: "Search for treasure", ic: "chest", col: "#f0cf78" },
  { kind: "traps_and_secrets", label: "Search traps & secret doors", ic: "door", col: "#8fd19a" },
];
const monName = m => m.name || (MON_META[m.t] ? MON_META[m.t][0] : m.t);
const tOpt = () => TOPT() || {};
const actionsLeftOf = t => t.actionsLeft ?? (t.actionDone ? 0 : 1);

// The weapons a hero can use on a monster now, from the options: [{weapon, how, dice}], the one in hand first.
function waysToAttack(mid) { return (tOpt().attacks || {})[mid] || []; }
// The monsters this hero can attack now, nearest first as the server lists them.
function targets() { return (tOpt().near || []).map(id => (S.monsters || {})[id]).filter(Boolean); }
// Legal monster targets for an active hero ability (melee-only abilities require melee/fists reach).
function abilityTargets(ab) {
  const near = targets();
  if (!ab || !ab.meleeOnly) return near;
  return near.filter(m => waysToAttack(m.id).some(w => w.how === "melee" || w.how === "fists"));
}

// What the turn's line says: what is left to do, as the big screen's banner says it.
function turnLine(t) {
  if (t.allyRoll != null) return t.allyLeft > 0 ? "Move your companion on the map, then end the turn." : "Your companion has moved. End the turn.";
  const left = actionsLeftOf(t);
  const steps = (t.moveLeft || 0) + (t.freeSteps || 0);
  if (steps > 0) return `${plural(steps, "square")} left to walk.`;
  if (left > 0) return `${plural(left, "action")} remaining this turn.`;
  return "No actions left. End the turn when ready.";
}

// The banner's line: the round, remaining action pips, and any free attacks/steps.
function bannerLine(t) {
  const left = actionsLeftOf(t);
  const pips = "\u25cf".repeat(Math.min(2, left)) + "\u25cb".repeat(Math.max(0, 2 - left));
  const extras = [];
  if ((t.freeAttacks || 0) > 0) extras.push(`+${t.freeAttacks} Free Attack`);
  if ((t.freeSteps || 0) > 0) extras.push(`+${plural(t.freeSteps, "Free Step")}`);
  return `Round ${S.round || 1} · ${pips} ${plural(left, "action")} left${extras.length ? " · " + extras.join(" · ") : ""}`;
}

// Fixed Movement: Start Move (1 Action), or show squares left + Walk on the map.
function moveBlock(hid, t, busy) {
  if (t.allyRoll != null) return `<button type="button" class="btn brass walkmap" data-act="openmap" ${busy ? "disabled" : ""}>${icon("boot", 20)}Move your companion on the map</button>`;
  const h = S.heroes[hid] || {};
  const stepsLeft = (t.moveLeft || 0) + (t.freeSteps || 0);
  const left = actionsLeftOf(t);
  const undo = (t.moved || (!!t.moveActionSpent && (t.moveLeft || 0) > 0)) && !t.noUndo;
  const undoLbl = t.moved ? "Take back" : "Cancel move";
  const undoBtn = undo ? `<button type="button" class="btn stone undo" data-act="undo" ${busy ? "disabled" : ""}>${icon("back", 18)}${undoLbl}</button>` : "";
  if (stepsLeft > 0) {
    const freeNote = (t.freeSteps || 0) > 0 && !(t.moveLeft > 0) ? "Nimble Step (free)" : `Fixed Move (${h.movement ?? 0})`;
    return `<div class="panel moved"><span class="dice"><span class="rdie wide">${stepsLeft}</span></span>
        <span class="lbl"><b>${plural(stepsLeft, "square")} left</b><small>${freeNote}</small></span>
        ${undoBtn}</div>
      <button type="button" class="btn brass walkmap" data-act="openmap" ${busy ? "disabled" : ""}>${icon("boot", 20)}Walk on the map</button>`;
  }
  const speed = h.movement ?? h.move ?? 0;
  return `<button type="button" class="btn blood rollmove" data-act="startmove" ${busy || left <= 0 ? "disabled" : ""}>
    <span class="dice"><span class="rdie wide">${speed}</span></span>
    <span class="lbl"><b>Move (${speed} squares)</b><small>1 Action · then walk on the map</small></span></button>${undoBtn}`;
}

// One action tile: a portrait or an icon, a title and a line under it.
function tile(act, lead, title, sub, busy, extra = "") {
  return `<button type="button" class="tile" data-act="${act}" ${extra} ${busy ? "disabled" : ""}>${lead}<b>${esc(title)}</b><small>${esc(sub)}</small></button>`;
}
const iconLead = (ic, col) => `<span class="lead">${icon(ic, 22, col)}</span>`;

// The tiles of what this hero can do now (only those: a greyed list of rules would crowd a phone). Search gets a line
// under the tiles when the rules hold it back, with the server's reason.
function actionTiles(hid, t, busy) {
  const to = tOpt(), canAct = actionsLeftOf(t) > 0, freeAtk = (t.freeAttacks || 0) > 0, out = [];
  const near = targets();
  if (near.length && (canAct || freeAtk)) {
    const m = near[0], close = Math.abs(m.x - S.heroes[hid].x) + Math.abs(m.y - S.heroes[hid].y) <= 1;
    const lbl = freeAtk ? "Free Attack" : "Attack";
    out.push(tile("attack", medal(monsterArt(m), 40, { ring: RED }), lbl,
      near.length > 1 ? `${near.length} monsters in reach` : `${cap(theMonster(m))} ${close ? "beside you" : "in sight"}`, busy));
  }
  const activeAb = (heroOpt(hid).abilities || []).filter(ab => !ab.passive && !ab.trigger);
  for (const ab of activeAb) {
    const cd = ab.cooldownLeft || 0;
    const usable = canAct && cd === 0 && (ab.target === "self" || abilityTargets(ab).length > 0);
    out.push(tile("ability", iconLead("star", "#f0cf78"), ab.name,
      cd > 0 ? `Cooldown ${cd}T` : ab.target === "self" ? "1 Action · self" : "1 Action · pick target",
      busy || !usable, `data-ab="${esc(ab.name)}"`));
  }
  const spells = (heroOpt(hid).spells || []).filter(c => !(c.cooldownLeft > 0 || c.used));
  if (canAct && to.canCast && spells.length) out.push(tile("spells", iconLead("star", "#9fc3ff"), "Cast a spell", `${plural(spells.length, "spell")} ready`, busy));
  const why = to.searchWhy || {};
  const open = SEARCH.filter(s => !why[s.kind]);
  if (canAct && open.length) out.push(tile("search", iconLead("chest", "#f0cf78"), "Search", open.map(s => s.kind === "traps_and_secrets" ? "traps & doors" : s.kind).join(", "), busy));
  for (const tr of to.disarm || []) {
    out.push(tile("disarm", iconLead("tool", "#f0cf78"), "Disarm (1A)", `the ${TRAP_NAME[tr.kind] || "trap"}`, busy || !canAct, `data-x="${tr.x}" data-y="${tr.y}"`));
  }
  const usable = (heroOpt(hid).items || []).filter(o => o.use || o.equip);
  const hNow = S.heroes[hid] || {};
  const slots = hNow.slots || {};
  const hasEquipped = !hNow.taken && EQUIP_SLOTS.some(([k]) => !!slots[k]);
  const hasTalisman = slots.accessory === "Arcane Talisman";
  if (usable.length || hasTalisman || hasEquipped) {
    const sub = usable.map(o => o.name).slice(0, 2).join(", ") || (hasTalisman ? "Arcane Talisman" : "Equip / unequip");
    out.push(tile("items", iconLead("flask", "#8fd19a"), "Items & Gear", sub, busy));
  }
  const wide = [];
  for (const vid of to.freeVines || []) wide.push(`<button type="button" class="btn stone" data-act="free" data-hero="${vid}" ${busy || !canAct ? "disabled" : ""}>${vid === hid ? "Break free of the vines" : `Free ${esc(theHero(vid))}`}</button>`);
  for (const fid of to.pickUp || []) wide.push(`<button type="button" class="btn stone" data-act="pickup" data-f="${esc(fid)}" ${busy ? "disabled" : ""}>Pick up the chest</button>`);
  if (to.throughDoor) wide.push(`<button type="button" class="btn brass" data-act="throughdoor" ${busy ? "disabled" : ""}>Through the door</button>`);
  for (const tr of to.transitions || []) wide.push(`<button type="button" class="btn brass" data-act="changezone" data-tr="${esc(tr.id)}" ${busy ? "disabled" : ""}>${esc(tr.label || `Go to ${tr.toZone}`)}</button>`);
  if (to.takeGold) wide.push(`<button type="button" class="btn stone" data-act="takegold" ${busy ? "disabled" : ""}>${icon("coin", 18, "#f0cf78")}Take the gold</button>`);
  if (to.dropGold) wide.push(`<button type="button" class="btn stone" data-act="dropgold" ${busy ? "disabled" : ""}>Put down the gold</button>`);
  const ally = escortedBy(hid);
  if (ally && t.allyRoll == null) {
    wide.push(`<button type="button" class="btn brass" data-act="allyroll" data-ally="${esc(ally.id)}" ${busy || t.leaveBlock ? "disabled" : ""}>${icon("boot", 18)}Move ${esc(allyMeta(ally).label)} (${ally.movement ?? 4} sq)</button>`);
  }
  let note = "";
  if (canAct && !open.length) note = why.treasure || why.traps_and_secrets || "";
  return `<div class="acts">${out.join("")}</div>${wide.join("")}${note ? `<p class="hint small why">${esc(note)}</p>` : ""}`;
}

// Ask Zargon: a small, quiet button under the hero's cards, away from the action tiles. A question is rare, and as a
// big tile beside Attack and Search it was easy to tap by mistake.
function askButton(busy) {
  return `<button type="button" class="btn ghost askz" data-act="ask" ${busy ? "disabled" : ""}>${medal(zargonArt(), 24, { ring: "#9b3b4a" })}Ask Malakor a question</button>`;
}

// What this hero asked Zargon and is still waiting for.
function waiting(hid) {
  const LABEL = { treasure: "Searching for treasure", secret: "Searching for secret doors", traps: "Searching for traps", spell: "A spell", other: "Your question", ruling: "A search" };
  const mine = (S.requests || []).filter(r => r.hero === hid);
  return mine.length ? `<div class="panel waitz">${medal(zargonArt(), 36, { ring: "#9b3b4a" })}<div><b>Malakor is thinking</b>
    ${mine.map(r => `<small>${esc(r.text ? `“${r.text}”` : (LABEL[r.kind] || r.kind))}</small>`).join("")}</div></div>` : "";
}

// My turn. ``mine``: every hero this phone plays (tabs); ``notice``: a line above (an attack waiting its turn);
// ``busy``: an intent is on its way (the buttons wait); ``faces``: the red dice of this turn's move, when known;
// ``rolling``: the red dice are rolling across the screen (the result shows once they land).
function turnScreen(hid, mine, notice, busy, faces, rolling) {
  const h = S.heroes[hid], t = S.turn || {};
  const st = figureStats(h);
  const escort = t.allyRoll != null;
  return `<section class="screen turn">
    <div class="col">
      ${heroTabs(hid, mine)}
      <div class="banner mine brass">${medal(heroArt(hid), 84, { ring: "#fff3c9", cls: "pop" })}
        <div><div class="bt">Your turn</div><div class="bs">${esc(bannerLine(t))}</div></div>
        <button type="button" class="iconbtn" data-act="menu" aria-label="Menu">${icon("menu", 22)}</button></div>
      ${notice ? `<div class="notice">${esc(notice)}</div>` : ""}
      <div class="vitals"><span class="row">${hearts(st.hp, st.maxHp, 15)} <b>${st.hp}/${st.maxHp}</b></span>
        <span>${icon("sword", 15, "#ff8f86")} +${st.accuracy} · ${st.power}d6</span>
        <span>${icon("shield", 15, "#e8dbbd")} ${st.evasion} / ${st.armor}</span>
        <span>${icon("boot", 15, "#c9bca6")} ${st.movement}</span>
        <span class="gold">${icon("coin", 17, "#f0cf78")}${h.gold || 0}</span></div>
      ${fxChips(h)}
      ${t.leaveBlock ? '<div class="notice">The ceiling is coming down! Scramble clear on the map: that ends your turn.</div>' : ""}
      ${escort ? `<div class="panel moved"><span class="dice"><span class="rdie">${t.allyLeft ?? t.allyRoll}</span></span><span class="lbl"><b>Your companion's move (${t.allyRoll} sq)</b><small>${esc(turnLine(t))}</small></span></div>` : moveBlock(hid, t, busy) + actionTiles(hid, t, busy)}
      ${waiting(hid)}
    </div>
    <div class="col">
      <div class="orn">Carrying</div>
      ${cardStrip(heroCards(hid), "kit")}
      ${askButton(busy)}
      <div class="grow"></div>
      <button type="button" class="btn blood big endturn" data-act="end" ${busy || t.leaveBlock ? "disabled" : ""}>${icon("hourglass", 20)}End turn</button>
    </div>
  </section>`;
}

// ---------- the sheets ----------
// Pick the monster (when there are several) and the weapon, then throw. ``sheet``: {mid, weapon} picked so far.
function attackSheet(hid, sheet) {
  const near = targets();
  const m = (S.monsters || {})[sheet.mid] || near[0];
  if (!m) return closedSheet("There is nothing to attack from here.");
  const ways = waysToAttack(m.id);
  const way = ways.find(w => w.weapon === sheet.weapon) || ways[0];
  const pick = near.length > 1 ? `<div class="targets">${near.map(x => `<button type="button" class="tgt${x.id === m.id ? " on" : ""}" data-act="target" data-mid="${esc(x.id)}">
      ${medal(monsterArt(x), 44, { ring: RED })}<span>${esc(monName(x))}</span></button>`).join("")}</div>` : "";
  const rows = ways.map(w => {
    const on = w === way, fists = w.weapon === "fists";
    const pic = fists ? `<span class="fist">${icon("sword", 26, "#c9bca6")}</span>` : cardImg({ name: w.weapon, deck: "armory" });
    const title = fists ? "Bare hands" : w.how === "shoot" ? `Shoot the ${w.weapon}` : w.how === "throw" ? `Throw the ${w.weapon}` : w.weapon;
    const acc = w.accuracy ?? (S.heroes[hid].accuracy ?? 0), pwr = w.power ?? w.dice ?? 1;
    const sub = `1d20 + ${acc} · ${pwr}d6 dmg${w.how === "throw" ? " · recovered out of combat" : ""}`;
    return `<button type="button" class="wpn${on ? " on" : ""}" data-act="weapon" data-w="${esc(w.weapon)}">${pic}
      <span class="wt"><b>${esc(title)}</b><small>${esc(sub)}</small></span>${on ? `<span class="tick">${icon("check", 15, "#2a1d06", 3)}</span>` : ""}</button>`;
  }).join("");
  const { hp: mHp, maxHp: mMax, evasion: mEva, armor: mArm } = figureStats(m);
  const wAcc = way ? (way.accuracy ?? (S.heroes[hid].accuracy ?? 0)) : 0;
  const wPwr = way ? (way.power ?? way.dice ?? 1) : 1;
  return `<div class="sheetbox atk" role="dialog" aria-label="Attack">
    <div class="grab"></div>
    ${pick}
    <div class="foehead">${medal(monsterArt(m), 76, { ring: RED, glow: "rgba(224,74,74,.4)" })}
      <div><h1>${esc(cap(attackTitle(way ? way.how : "melee", way && way.weapon, m)))}</h1>
      <div class="foestats"><span>${hearts(mHp, mMax, 14)}${mHp}/${mMax} HP</span>
        <span>${icon("shield", 15, "#e8dbbd")}Eva ${mEva} · Arm ${mArm}</span></div></div></div>
    <div class="orn">With</div>
    ${rows}
    ${sheetMsg(sheet)}
    <button type="button" class="btn blood big" data-act="attackgo" data-mid="${esc(m.id)}" data-w="${esc(way ? way.weapon : "")}" ${way ? "" : "disabled"}>${icon("sword", 24)}Attack (1d20+${wAcc}, ${wPwr}d6)</button>
    <button type="button" class="btn ghost" data-act="sheetclose">Not now</button>
  </div>`;
}

// Active Hero Ability target picker (Reckless Strike, Shield Bash, Piercing Shot).
function abilitySheet(hid, sheet) {
  const ab = (heroOpt(hid).abilities || []).find(a => a.name === sheet.ability);
  if (!ab) return closedSheet("Ability unavailable.");
  const near = abilityTargets(ab);
  const emptyMsg = ab.meleeOnly ? "No monster in melee reach." : "No monster in reach.";
  const opts = near.map(m => `<button type="button" class="tgt" data-act="abilitygo" data-ab="${esc(ab.name)}" data-target="${esc(m.id)}">
    ${medal(monsterArt(m), 44, { ring: RED })}<span>${esc(monName(m))}</span></button>`).join("");
  return `<div class="sheetbox spells" role="dialog" aria-label="${esc(ab.name)}">
    <div class="grab"></div><h1 class="sh">${esc(ab.name)}</h1>
    <div class="panel spelltext"><b>${esc(ab.name)}</b><small>${esc(ab.text || "")}</small></div>
    <div class="orn">Choose target</div>
    <div class="targets">${opts || `<span class="muted">${emptyMsg}</span>`}</div>
    ${sheetMsg(sheet)}
    <button type="button" class="btn ghost" data-act="sheetclose">Not now</button>
  </div>`;
}

// The spells this hero still has, then the picked spell's targets (as the big screen's spell picker).
function spellSheet(hid, sheet) {
  const book = heroOpt(hid).spells || [];
  const grid = `<div class="cards spellgrid">${book.map(c => {
    const cd = c.cooldownLeft || 0, spent = cd > 0 || c.used;
    const stamp = cd > 0 ? `CD ${cd}T` : (c.used ? "CD" : "");
    return `<button type="button" class="cardbtn${spent ? " spent" : ""}${sheet.spell === c.name ? " picked" : ""}" data-act="spell" data-name="${esc(c.name)}" ${spent ? "disabled" : ""} aria-label="${esc(c.name)}">
      ${cardImg({ name: c.name, deck: "spells" })}${stamp ? `<span class="stamp">${esc(stamp)}</span>` : ""}<span class="cap">${esc(c.name)}</span></button>`;
  }).join("")}</div>`;
  let tg = "";
  const card = book.find(c => c.name === sheet.spell);
  if (card) {
    const kind = card.target, opts = [];
    if (kind === "hero") for (const id of S.order || []) if (S.heroes[id] && S.heroes[id].alive) {
      opts.push(`<button type="button" class="tgt" data-act="cast" data-target="${id}">${medal(heroArt(id), 44)}<span>${esc(HERO_META[id].label)}${id === hid ? " (you)" : ""}</span></button>`);
    }
    if (kind === "monster" || kind === "any") for (const m of Object.values(S.monsters || {})) {
      opts.push(`<button type="button" class="tgt" data-act="cast" data-target="${esc(m.id)}">${medal(monsterArt(m), 44, { ring: RED })}<span>${esc(monName(m))}</span></button>`);
    }
    if (kind === "any") for (const [k, v] of Object.entries(S.doors || {})) if (v === "closed") {
      opts.push(`<button type="button" class="tgt door" data-act="cast" data-door="${esc(k)}"><span class="lead">${icon("door", 22)}</span><span>A closed door</span></button>`);
    }
    tg = `<div class="panel spelltext"><b>${esc(card.name)}</b><small>${esc(card.text || "")}</small></div>
      <div class="orn">Cast it on</div><div class="targets">${opts.join("") || '<span class="muted">Nothing to cast it on right now.</span>'}</div>`;
  }
  return `<div class="sheetbox spells" role="dialog" aria-label="Cast a spell">
    <div class="grab"></div><h1 class="sh">Cast a spell</h1>
    ${tg}${sheetMsg(sheet)}
    ${card ? "" : '<p class="hint small">Pick a spell. You must be able to see its target.</p>'}
    ${grid}
    <button type="button" class="btn ghost" data-act="sheetclose">Close</button>
  </div>`;
}

// The items this hero can use (or put on) now; one that needs a target asks for it.
function itemSheet(hid, sheet) {
  const io = heroOpt(hid).items || [], items = (S.items || {})[hid] || [], h = S.heroes[hid] || {};
  const slots = h.slots || {}, thrown = new Set(h.thrownWeapons || []);
  const canAct = actionsLeftOf(S.turn || {}) > 0 && !h.taken;
  const hasTalisman = slots.accessory === "Arcane Talisman";
  const mode = h.talismanMode || "accuracy";
  const talismanRow = hasTalisman ? `<div class="item">${cardImg({ name: "Arcane Talisman", deck: "armory" })}<div class="it"><b>Arcane Talisman (Free Toggle)</b><div class="row">
    <button type="button" class="btn ${mode === "accuracy" ? "brass" : "stone"}" data-act="talisman" data-mode="accuracy">+1 Acc</button>
    <button type="button" class="btn ${mode === "power" ? "brass" : "stone"}" data-act="talisman" data-mode="power">+1d6 Pwr</button></div></div></div>` : "";
  const equippedRows = h.taken ? "" : EQUIP_SLOTS.map(([slotKey, slotLabel]) => {
    const name = slots[slotKey];
    if (!name) return "";
    const isThrown = thrown.has(name);
    return `<div class="item">${cardImg({ name, deck: "armory" })}<div class="it"><b>${esc(name)}</b><small class="muted">${esc(slotLabel)}${isThrown ? " · Thrown" : ""}</small><div class="row">
      <button type="button" class="btn stone" data-act="unequipgear" data-slot="${slotKey}" ${!canAct || isThrown ? "disabled" : ""}>Unequip (1A)</button></div></div></div>`;
  }).filter(Boolean).join("");
  const rows = items.map((name, i) => {
    const o = io[i] || {};
    if (!o.use && !o.equip) return "";
    const acts = [];
    if (o.use) acts.push(`<button type="button" class="btn brass" data-act="use" data-i="${i}">Use${o.actionCost === 0 ? " (Free)" : " (1A)"}</button>`);
    if (o.equip) acts.push(`<button type="button" class="btn stone" data-act="equipgear" data-i="${i}">Equip (1A)</button>`);
    let pick = "";
    if (sheet.idx === i && o.target) {
      const opts = o.target === "monster" ? Object.values(S.monsters || {}).map(m => [m.id, monName(m), monsterArt(m), RED])
        : (S.order || []).filter(id => S.heroes[id] && !S.heroes[id].alive && !S.heroes[id].escaped).map(id => [id, HERO_META[id].label, heroArt(id), ""]);
      pick = `<div class="targets">${opts.map(([v, l, art, ring]) => `<button type="button" class="tgt" data-act="usetarget" data-i="${i}" data-target="${esc(v)}">${medal(art, 44, ring ? { ring } : {})}<span>${esc(l)}</span></button>`).join("") || '<span class="muted">No one to choose.</span>'}</div>`;
    }
    return `<div class="item">${cardImg({ name, deck: null })}<div class="it"><b>${esc(name)}</b><div class="row">${acts.join("")}</div></div></div>${pick}`;
  }).join("");
  return `<div class="sheetbox items" role="dialog" aria-label="Items and Gear">
    <div class="grab"></div><h1 class="sh">Items &amp; Gear</h1>
    ${talismanRow}${rows}${equippedRows ? `<div class="orn">Equipped</div>${equippedRows}` : ""}
    ${!talismanRow && !rows && !equippedRows ? '<p class="muted">Nothing to use or equip right now.</p>' : ""}${sheetMsg(sheet)}
    <button type="button" class="btn ghost" data-act="sheetclose">Close</button>
  </div>`;
}

// The three searches, each with the server's reason when the rules hold it back.
function searchSheet(hid, sheet) {
  const why = tOpt().searchWhy || {};
  return `<div class="sheetbox search" role="dialog" aria-label="Search">
    <div class="grab"></div><h1 class="sh">Search</h1>
    <p class="hint small">A search costs 1 Action. Malakor tells you what you find.</p>
    ${SEARCH.map(s => `<button type="button" class="srow" data-act="searchgo" data-kind="${s.kind}" ${why[s.kind] ? "disabled" : ""}>
      <span class="lead">${icon(s.ic, 24, s.col)}</span><span class="wt"><b>${s.label}</b>${why[s.kind] ? `<small>${esc(why[s.kind])}</small>` : ""}</span></button>`).join("")}
    ${sheetMsg(sheet)}
    <button type="button" class="btn ghost" data-act="sheetclose">Not now</button>
  </div>`;
}

// A question for Zargon, in the player's words (the "other" request, as the big screen's Ask box).
function askSheet(sheet) {
  return `<div class="sheetbox ask" role="dialog" aria-label="Ask Malakor">
    <div class="grab"></div>
    <div class="foehead">${medal(zargonArt(), 56, { ring: "#9b3b4a" })}<div><h1>Ask Malakor</h1><small class="muted">A rules question, or something you try</small></div></div>
    <textarea id="askText" rows="3" maxlength="400" placeholder="Can I jump over the pit?">${esc(sheet.text || "")}</textarea>
    ${sheetMsg(sheet)}
    <button type="button" class="btn brass big" data-act="asksend">Ask</button>
    <button type="button" class="btn ghost" data-act="sheetclose">Not now</button>
  </div>`;
}

// A fallen hero's last chance (S.options.dying, hqgm/rules/options.py death_saves): the same choices as the big
// screen's, then let them fall.
function dyingSheet(d) {
  return `<div class="sheetbox dying" role="dialog" aria-label="Fallen">
    <div class="grab"></div>
    <div class="foehead">${medal(heroArt(d.hero), 64, { cls: "gone" })}<div><h1>${esc(theHero(d.hero, true))} has fallen!</h1>
      <small class="muted">Save them now, or they stay fallen for the rest of the quest.</small></div></div>
    ${d.choices.map((c, i) => `<button type="button" class="btn brass" data-act="save" data-i="${i}">${esc(c.label)}</button>`).join("")}
    <button type="button" class="btn stone" data-act="letfall">Let ${esc(theHero(d.hero))} fall</button>
  </div>`;
}

function sheetMsg(sheet) { return sheet && sheet.msg ? `<div class="sheetmsg" role="alert">${esc(sheet.msg)}</div>` : ""; }
function closedSheet(text) {
  return `<div class="sheetbox" role="dialog"><div class="grab"></div><p class="muted">${esc(text)}</p>
    <button type="button" class="btn ghost" data-act="sheetclose">Close</button></div>`;
}

// The sheet up now. ``sheet``: {kind, ...} (main.js phone.sheet).
function sheetHtml(hid, sheet) {
  if (sheet.kind === "attack") return attackSheet(hid, sheet);
  if (sheet.kind === "ability") return abilitySheet(hid, sheet);
  if (sheet.kind === "spells") return spellSheet(hid, sheet);
  if (sheet.kind === "items") return itemSheet(hid, sheet);
  if (sheet.kind === "search") return searchSheet(hid, sheet);
  if (sheet.kind === "ask") return askSheet(sheet);
  return "";
}

export { dyingSheet, sheetHtml, targets, turnScreen, waysToAttack };
