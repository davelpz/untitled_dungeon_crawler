// phone/screens.js: what each screen of the phone page shows (issue #106): pick your hero, my hero (when it is not my
// turn); plus the card viewer and the menu. My turn is turn.js; the Defend and Attack screens draw themselves while
// the dice play out (defend.js, attack.js).
//
// What it owns: turning game/state (S, read only) and the phone's own choices (which heroes it plays) into markup.
// What it does not: send anything, keep any state, or decide which screen is up (main.js). It computes no rules:
// what a hero may do comes from S.options, like everything the big board offers.
import { esc, FX_BAD, FX_LABEL, HERO_META, heroOpt, maxHpOf, S, theHero } from "../board/core.js";
import { EQUIP_SLOTS, figureStats } from "../shared.js";
import { cardSrc } from "../board/cardfiles.js";
import { hearts, heroArt, icon, medal, portraitBox, zargonArt } from "./art.js";

// ---------- pieces ----------
function moveLabel(h) { return `${h.movement ?? h.move ?? 0} sq`; }
function statTile(ic, color, value, label, cls = "") {
  return `<div class="stat ${cls}">${icon(ic, 20, color)}<b>${esc(value)}</b><small>${label}</small></div>`;
}
// A hero's cards: 4 active equipment slots (Main Hand, Off-Hand, Body, Accessory), then Backpack items.
function heroCards(hid) {
  const h = S.heroes[hid], out = [];
  const thrown = new Set(h.thrownWeapons || []);
  const slots = h.slots || {};
  if (Object.keys(slots).length) {
    for (const [k, cap] of EQUIP_SLOTS) {
      if (slots[k]) out.push({ name: slots[k], deck: "armory", cap, stamp: thrown.has(slots[k]) ? "Thrown" : "" });
    }
  } else {
    const owned = (h.weapons || [h.weapon]).filter(Boolean);
    owned.forEach(w => out.push({ name: w, deck: "armory", cap: "Weapon", stamp: thrown.has(w) ? "Thrown" : "" }));
  }
  ((S.items || {})[hid] || []).forEach(it => out.push({ name: it, deck: null, cap: "Item" }));
  ((S.itemsUsed || {})[hid] || []).forEach(it => out.push({ name: it, deck: null, cap: "Used", stamp: "Used" }));
  return out;
}
function spellCards(hid) {
  return (heroOpt(hid).spells || []).map(c => {
    const cd = c.cooldownLeft || 0;
    return { name: c.name, deck: "spells", cap: c.school, stamp: cd > 0 ? `CD ${cd}T` : (c.used ? "CD" : "") };
  });
}
function cardImg(c, cls = "") {
  const src = cardSrc(c.name, c.deck);
  return src ? `<img class="cardimg ${cls}" src="${esc(src)}" alt="${esc(c.name)}" draggable="false">`
    : `<span class="cardimg ph ${cls}">${esc(c.name)}</span>`;
}
function cardStrip(list, group) {
  return `<div class="cards">${list.map((c, i) => `<button type="button" class="cardbtn${c.stamp ? " spent" : ""}" data-act="card" data-group="${group}" data-i="${i}" aria-label="${esc(c.name)}: show the card">`
    + cardImg(c) + (c.stamp ? `<span class="stamp">${esc(c.stamp)}</span>` : "") + `<span class="cap">${esc(c.name)}</span></button>`).join("")}</div>`;
}
// The hero's lines of the log, newest first: what happened to them (hit, gold, a trap) from the board's own log.
function heroFeed(hid, n = 4) {
  const m = HERO_META[hid] || {}, names = [m.label, `the ${m.type}`, `The ${m.type}`].filter(Boolean);
  const lines = (S.log || []).filter(e => e && typeof e.m === "string" && names.some(x => e.m.includes(x)));
  return lines.slice(-n).reverse().map(e => {
    const t = e.m;
    let ic = "dice", col = "#c9bca6", tag = "";
    const lost = t.match(/= (\d+) dmg|loses (\d+) (?:HP|Body)/), gold = t.match(/(\d+) gold/i);
    if (lost) { ic = "sword"; col = "#ff8f86"; tag = `<b class="neg">-${lost[1] || lost[2]}</b>`; }
    else if (gold) { ic = "coin"; col = "#f0cf78"; tag = `<b class="gold">+${gold[1]}</b>`; }
    else if (/trap/i.test(t)) { ic = "tool"; col = "#8fd19a"; }
    else if (/potion|heal|drinks/i.test(t)) { ic = "flask"; col = "#8fd19a"; }
    else if (/finds|found|treasure/i.test(t)) { ic = "chest"; col = "#f0cf78"; }
    else if (/attacks|slays|defeats|kills/i.test(t)) { ic = "sword"; col = "#ff8f86"; }
    return `<li><span class="chip">${icon(ic, 16, col)}</span><span class="txt">${esc(t)}</span>${tag}</li>`;
  }).join("");
}
function fxChips(h) {
  const list = (h.effects || []).map(e => `<span class="fx${FX_BAD.has(e.kind) ? " bad" : ""}">${esc((FX_LABEL[e.kind] || (() => e.kind))(e))}</span>`);
  if (!h.alive && h.escaped) list.unshift('<span class="fx good">Escaped</span>');
  else if (!h.alive) list.unshift('<span class="fx bad">Fallen</span>');
  if (h.carrying) list.push(`<span class="fx">Carrying the ${esc(h.carrying)}</span>`);
  if (h.taken) list.push('<span class="fx bad">Equipment taken</span>');
  if ((h.thrownWeapons || []).length) list.push(`<span class="fx">Thrown: ${esc(h.thrownWeapons.join(", "))}</span>`);
  return list.length ? `<div class="fxrow">${list.join("")}</div>` : "";
}

// ---------- screens ----------
// No game yet (a fresh server) or no heroes: say what the table must do.
function waitScreen(text) {
  return `<section class="screen wait">
    <div class="brand"><div class="logo">Blade &amp; Sorcery</div><div class="orn">The Table</div></div>
    <div class="panel waitbox">${medal(zargonArt(), 72, { ring: "#9b3b4a" })}<p>${esc(text)}</p></div>
  </section>`;
}

// Pick your hero (or two). ``picks``: the hero ids ticked so far. ``mine``: the heroes this phone plays now; when it
// plays some (the picker opened from the menu's "Change heroes"), the screen also offers Cancel and a way to stop
// playing on this phone altogether (unticking every hero would leave "Play as" with nothing to play).
function joinScreen(picks, mine = []) {
  const order = (S.order || Object.keys(S.heroes || {})).filter(id => S.heroes[id]);
  const tiles = order.map(id => {
    const h = S.heroes[id], m = HERO_META[id] || {}, on = picks.has(id);
    return `<button type="button" class="jtile${on ? " on" : ""}" data-act="pick" data-hero="${id}" aria-pressed="${on}" style="--c:${m.color || "#8a6d1f"}">
      ${portraitBox(heroArt(id))}
      ${on ? `<span class="tick">${icon("check", 16, "#2a1d06", 3)}</span>` : ""}
      <span class="jfoot"><span class="jname"><b>${esc(m.label || id)}</b>${m.label !== m.type ? `<em>${esc(m.type || "")}</em>` : ""}</span>
        <span class="jstats"><span>${hearts(1, 1, 14)}${maxHpOf(h)}</span><span>${icon("sword", 13, "#ff8f86")}+${h.accuracy ?? 0} · ${h.power ?? h.attack ?? 1}d6</span><span>${icon("shield", 13, "#e8dbbd")}${h.evasion ?? 10}</span></span></span>
    </button>`;
  }).join("");
  const names = order.filter(id => picks.has(id)).map(id => (HERO_META[id] || {}).label || id);
  const changing = mine.length > 0;
  const label = names.length ? `Play as ${names.join(" and ")}` : changing ? "Tick a hero to play" : "Tap your hero";
  return `<section class="screen join">
    <div class="brand"><div class="logo">Blade &amp; Sorcery</div><div class="orn">The Table</div></div>
    <div class="jhead"><h1>Choose your hero</h1><p>${esc(questTitle())}</p></div>
    <div class="jgrid">${tiles}</div>
    <p class="hint">${changing ? "Tap a hero to tick it or untick it." : "Playing two heroes? Tap a second one too."}</p>
    <div class="grow"></div>
    <button type="button" class="btn blood big" data-act="join" ${names.length ? "" : "disabled"}>${esc(label)}</button>
    ${changing ? `<div class="row2 jchange"><button type="button" class="btn stone" data-act="joincancel">Cancel</button>
      <button type="button" class="btn stone" data-act="leave">${icon("close", 18)}Stop playing on this phone</button></div>`
      : `<p class="hint small">${icon("sound", 16)} This also turns on your phone's sounds.</p>`}
  </section>`;
}
function questTitle() {
  const b = S.board || {}, n = S.quest;
  return n && b.name ? `Quest ${n} · ${b.name}` : b.name || "";
}

// Whose turn it is, from where this hero stands.
function turnBanner(hid) {
  const round = `<span class="round">${icon("hourglass", 18, "#d9b25a")}Round ${S.round || 1}</span>`;
  if (S.phase === "heroes" && S.active === hid) {
    return `<div class="banner mine brass">${medal(heroArt(hid), 84, { ring: "#fff3c9", cls: "pop" })}
      <div><div class="bt">Your turn</div><div class="bs">Round ${S.round || 1}</div></div></div>`;
  }
  if (S.phase === "heroes" && S.active && HERO_META[S.active]) {
    const order = (S.order || []).filter(id => S.heroes[id] && S.heroes[id].alive);
    const next = order[(order.indexOf(S.active) + 1) % order.length] === hid;
    return `<div class="banner panel">${medal(heroArt(S.active), 44)}
      <div><div class="bt">${esc(HERO_META[S.active].label)}'s turn</div><div class="bs">${next ? "You play next" : "Watch the big screen"}</div></div>${round}</div>`;
  }
  if (S.phase === "zargon") {
    return `<div class="banner panel zargon">${medal(zargonArt(), 44, { ring: "#9b3b4a" })}
      <div><div class="bt">Malakor's turn</div><div class="bs">His monsters stir</div></div>${round}</div>`;
  }
  const what = S.phase === "armory" ? "Between quests: the armory is open on the big screen" : S.phase === "over" ? "The quest is over" : "Waiting for the table";
  return `<div class="banner panel"><div><div class="bt">${esc(what)}</div></div></div>`;
}

// My hero: the card, whose turn it is, what they carry, what happened to them. ``mine``: every hero this phone
// plays (tabs when there are two); ``notice``: a line to show above the card (an attack waiting its turn).
// One tab per hero this phone plays (none for one hero); a dot marks the one whose turn it is.
function heroTabs(hid, mine) {
  return mine.length > 1 ? `<div class="tabs" role="tablist">${mine.filter(id => S.heroes[id]).map(id => {
    const on = id === hid, act = S.phase === "heroes" && S.active === id;
    return `<button type="button" role="tab" aria-selected="${on}" class="tab${on ? " on" : ""}" data-act="tab" data-hero="${id}">${medal(heroArt(id), 30)}${esc(HERO_META[id].label)}${act ? '<span class="dot"></span>' : ""}</button>`;
  }).join("")}</div>` : "";
}

function heroScreen(hid, mine, notice) {
  const h = S.heroes[hid], m = HERO_META[hid] || {};
  const tabs = heroTabs(hid, mine);
  const spells = spellCards(hid), ready = spells.filter(c => !c.stamp).length;
  const abilities = heroOpt(hid).abilities || [];
  const feed = heroFeed(hid);
  const { hp, maxHp, accuracy: acc, power: pwr, evasion: eva, armor: arm } = figureStats(h);
  return `<section class="screen hero">
    <div class="col">
      ${tabs}
      <header class="hhead">${medal(heroArt(hid), 64, { cls: h.alive ? "" : "gone" })}
        <div class="who"><div class="name">${esc(m.label || hid)}</div><div class="role">${esc([m.label !== m.type ? m.type : "", m.role].filter(Boolean).join(" · "))}</div></div>
        <button type="button" class="iconbtn" data-act="menu" aria-label="Menu">${icon("menu", 22)}</button></header>
      ${notice ? `<div class="notice">${esc(notice)}</div>` : ""}
      ${turnBanner(hid)}
      <div class="panel sheet">
        <div class="pips"><span class="row">${hearts(hp, maxHp, 18)}</span><span class="num"><b class="body">${hp}</b> / ${maxHp} HP</span></div>
        <div class="stats">${statTile("sword", "#ff8f86", `+${acc} / ${pwr}d6`, "Acc / Pwr")}${statTile("shield", "#e8dbbd", `${eva} / ${arm}`, "Eva / Arm")}
          ${statTile("boot", "#c9bca6", moveLabel(h), "Move")}${statTile("coin", "#f0cf78", h.gold || 0, "Gold", "gold")}</div>
        ${fxChips(h)}
      </div>
    </div>
    <div class="col">
      ${abilities.length ? `<div class="orn">Abilities</div><ul class="feed">${abilities.map(ab => {
        const badge = ab.passive ? "Passive" : ab.trigger ? "Trigger" : ab.cooldownLeft > 0 ? `CD ${ab.cooldownLeft}T` : "Ready";
        return `<li><span class="txt"><b>${esc(ab.name)}</b>: ${esc(ab.text || "")}</span><b class="gold">${esc(badge)}</b></li>`;
      }).join("")}</ul>` : ""}
      <div class="orn">Equipment &amp; Backpack</div>
      ${cardStrip(heroCards(hid), "kit")}
      ${spells.length ? `<div class="orn">Spells · ${ready}/${spells.length} ready</div>${cardStrip(spells, "spells")}` : ""}
      ${feed ? `<div class="orn">What happened to you</div><ul class="feed">${feed}</ul>` : ""}
    </div>
  </section>`;
}

// The full-size card, over everything. ``list``: the cards it pages through; ``i``: the one shown.
// ``give``: on the owner's own turn, a weapon or an unused item can be handed over (S.options.turn.giveTo, the heroes
// hqgm.rules.items.give_item takes): {to: [hero ids], open: the heroes are showing, busy, msg}, or null.
function giveBlock(c, give) {
  const givable = ["Main Hand", "Off-Hand", "Body", "Accessory", "Weapon", "Item"].includes(c.cap);
  if (!give || !give.to.length || !givable) return "";
  if (!give.open) return `<button type="button" class="btn stone givebtn" data-act="giveopen" ${give.busy ? "disabled" : ""}>${icon("swap", 20)}Give to another hero</button>`;
  return `<div class="give"><b>Give the ${esc(c.name)} to</b><div class="givewho">${give.to.map(id =>
    `<button type="button" class="givehero" data-act="giveto" data-hero="${esc(id)}" ${give.busy ? "disabled" : ""}>${medal(heroArt(id), 58)}<span>${esc(HERO_META[id] ? HERO_META[id].label : id)}</span></button>`).join("")}</div>
    ${give.msg ? `<div class="sheetmsg">${esc(give.msg)}</div>` : ""}</div>`;
}
function cardView(list, i, owner, give = null) {
  const c = list[i];
  if (!c) return "";
  const thumbs = list.length > 1 ? `<div class="thumbs">${list.map((x, k) => `<button type="button" class="thumb${k === i ? " on" : ""}" data-act="cardto" data-i="${k}" aria-label="${esc(x.name)}">${cardImg(x)}</button>`).join("")}</div>` : "";
  return `<div class="cvhead">${owner ? medal(heroArt(owner), 40) : ""}<span class="cvwho">${esc(owner ? `${theHero(owner, true)} carries` : "")}</span>
      <button type="button" class="iconbtn" data-act="cardclose" aria-label="Close">${icon("close", 20)}</button></div>
    <div class="cvcard">${cardImg(c, "big")}${c.stamp ? `<span class="stamp">${esc(c.stamp)}</span>` : ""}</div>
    ${giveBlock(c, give)}${thumbs}`;
}

// The menu: the map, change heroes, sound.
function menuSheet(sound) {
  return `<div class="sheetbox" role="dialog" aria-label="Menu">
    <div class="grab"></div>
    <button type="button" class="btn stone" data-act="openmap">${icon("boot", 20)}Map of the dungeon</button>
    <button type="button" class="btn stone" data-act="change">${icon("swap", 20)}Change heroes</button>
    <button type="button" class="btn stone" data-act="sound" aria-pressed="${sound}">${icon(sound ? "sound" : "mute", 20)}Sound ${sound ? "on" : "off"}</button>
    <button type="button" class="btn ghost" data-act="menuclose">Close</button>
  </div>`;
}

export { cardImg, cardStrip, cardView, fxChips, heroCards, heroScreen, heroTabs, joinScreen, menuSheet, spellCards, waitScreen };
