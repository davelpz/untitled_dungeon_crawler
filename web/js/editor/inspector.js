// editor/inspector.js: Entity Inspector for the Visual Quest Editor (issue #25).
// Owns rendering and live editing of every selected entity: Monster (stats, Dread spells, statue,
// immunities, harmedOnlyBy), Door/Secret Door, Furniture, Trap (square, auto block, chest trap),
// Transition, Blocked, and Letter/Note (loot items, chest traps, requires, when triggers, do effects).

import { allQuestMonsters, deleteEntity, ensureFurnitureLootNote, zoneIds } from "./model.js";

const $ = id => document.getElementById(id);

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" })[c]);
}

function chipListHtml(items, attr) {
  if (!items || !items.length) return `<div class="ed-dim">None.</div>`;
  return items.map((label, i) =>
    `<div class="ed-note-row"><span>${esc(label)}</span><button type="button" ${attr}="${i}" title="Remove">&times;</button></div>`
  ).join("");
}

function effectSummary(e) {
  if (!e || typeof e !== "object") return "?";
  const k = e.do || "?";
  if (k === "scroll") return `scroll: "${(e.text || "").slice(0, 28)}"`;
  if (k === "give") return `give: ${e.item || "?"} (${e.to || "searcher"})`;
  if (k === "addAlly") return `addAlly: ${(e.ally && e.ally.name) || "?"}`;
  if (k === "placeMonster") return `placeMonster: ${(e.monster && e.monster.id) || "?"} (${(e.monster && e.monster.t) || "?"})`;
  if (k === "wake" || k === "attack") return `${k}: ${e.monster || "?"}`;
  if (k === "moveFurniture") return `moveFurniture: ${e.furniture || "?"}`;
  if (k === "revealSecretDoor") return `revealSecretDoor: ${e.door || "?"}`;
  if (k === "mine") return `mine: ${e.gold || 0}g`;
  return k;
}

function buildDefaultEffect(kind, z, meta) {
  if (kind === "scroll") return { do: "scroll", text: "A message appears!" };
  if (kind === "give") return { do: "give", item: (meta.items && meta.items[0]) || "Potion of Healing", to: "searcher" };
  if (kind === "addAlly") return { do: "addAlly", ally: { id: "ally1", name: "Sir Ragnar", x: 1, y: 1, hp: 6, movement: 4, color: "#c99a45" } };
  if (kind === "placeMonster") return { do: "placeMonster", monster: { id: "pm1", t: "goblin", x: 1, y: 1 } };
  if (kind === "wake") {
    const st = (z.monsters || []).find(m => m.statue === "asleep") || (z.monsters || [])[0];
    return { do: "wake", monster: st ? st.id : "m1" };
  }
  if (kind === "attack") {
    const m = (z.monsters || [])[0];
    return { do: "attack", monster: m ? m.id : "m1", approach: true };
  }
  if (kind === "moveFurniture") {
    const f = (z.furniture || [])[0];
    return { do: "moveFurniture", furniture: f ? f.id : "fn1", to: [[1, 1]] };
  }
  if (kind === "revealSecretDoor") {
    const sd = (z.secretDoors || [])[0];
    return { do: "revealSecretDoor", door: sd ? sd.key : "V:1:1" };
  }
  if (kind === "revealAll") return { do: "revealAll", openDoors: false };
  if (kind === "findEquipment") return { do: "findEquipment" };
  if (kind === "mine") return { do: "mine", gold: 5000 };
  if (kind === "stone") return { do: "stone", turns: 5 };
  return { do: kind };
}

function renderMonsterInspector(body, title, m, meta, ctx) {
  title.textContent = `Monster: ${m.id} (${m.x},${m.y})`;
  const monOpts = Object.entries(meta.monsters)
    .map(([id, info]) => `<option value="${esc(id)}"${id === m.t ? " selected" : ""}>${esc(info.name)}</option>`).join("");
  const cardOpts = `<option value="">(Any weapon / spell)</option>` +
    (meta.items || []).map(c => `<option value="${esc(c)}"${c === m.harmedOnlyBy ? " selected" : ""}>${esc(c)}</option>`).join("");
  const dreadOpts = (meta.dreadSpells || []).map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
  const spellEntries = Object.entries(m.spells || {});
  const spellRows = spellEntries.length
    ? spellEntries.map(([sp, n]) =>
      `<div class="ed-note-row"><span>${esc(sp)} &times;${n}</span><button type="button" data-rm-spell="${esc(sp)}">&times;</button></div>`
    ).join("")
    : `<div class="ed-dim">No Dread spells.</div>`;

  body.innerHTML = `<label>Type <select id="inspMonType">${monOpts}</select></label>` +
    `<label>Boss Name <input type="text" id="inspMonName" value="${esc(m.name || "")}" placeholder="Optional boss name"></label>` +
    `<label class="ed-chk"><input type="checkbox" id="inspMonTitled"${m.titled ? " checked" : ""}> Titled ("the Witch Lord")</label>` +
    `<div class="ed-grid2">` +
    `<label>HP <input type="number" id="inspMonHp" min="1" value="${m.hp ?? ""}" placeholder="default"></label>` +
    `<label>Move <input type="number" id="inspMonMove" min="1" value="${m.movement ?? ""}" placeholder="default"></label>` +
    `<label>Accuracy <input type="number" id="inspMonAcc" value="${m.accuracy ?? ""}" placeholder="default"></label>` +
    `<label>Power (d6) <input type="number" id="inspMonPwr" min="1" value="${m.power ?? ""}" placeholder="default"></label>` +
    `<label>Evasion <input type="number" id="inspMonEva" min="1" value="${m.evasion ?? ""}" placeholder="default"></label>` +
    `<label>Armor <input type="number" id="inspMonArm" min="0" value="${m.armor ?? ""}" placeholder="default"></label>` +
    `</div>` +
    `<div class="ed-grid2">` +
    `<label>Statue <select id="inspMonStatue"><option value="">No</option><option value="asleep"${m.statue === "asleep" ? " selected" : ""}>asleep</option><option value="awake"${m.statue === "awake" ? " selected" : ""}>awake</option></select></label>` +
    `<label>Immune (comma sep) <input type="text" id="inspMonImmune" value="${esc((m.immune || []).join(", "))}" placeholder="Fire, spells"></label>` +
    `</div>` +
    `<label>Harmed Only By <select id="inspMonHarmed">${cardOpts}</select></label>` +
    `<label>Dread Spells<div class="ed-row"><select id="inspSpellSel">${dreadOpts}</select><input type="number" id="inspSpellCnt" min="1" value="1" style="width:52px"><button type="button" id="inspSpellAdd">+</button></div></label>` +
    `<div id="inspSpellList">${spellRows}</div>` +
    ctx.delBtn;

  $("inspMonType").addEventListener("change", e => { m.t = e.target.value; ctx.redraw(false); });
  $("inspMonName").addEventListener("input", e => {
    const v = e.target.value.trim();
    if (v) m.name = v; else { delete m.name; delete m.titled; $("inspMonTitled").checked = false; }
    ctx.redraw(false);
  });
  $("inspMonTitled").addEventListener("change", e => {
    if (e.target.checked && m.name) m.titled = true;
    else { delete m.titled; e.target.checked = false; }
  });
  for (const [elId, key] of [["inspMonHp", "hp"], ["inspMonMove", "movement"], ["inspMonAcc", "accuracy"],
    ["inspMonPwr", "power"], ["inspMonEva", "evasion"], ["inspMonArm", "armor"]]) {
    $(elId).addEventListener("change", e => {
      const raw = e.target.value.trim();
      if (raw === "") delete m[key];
      else m[key] = Number(raw);
    });
  }
  $("inspMonStatue").addEventListener("change", e => {
    if (e.target.value) m.statue = e.target.value; else delete m.statue;
    ctx.redraw(false);
  });
  $("inspMonImmune").addEventListener("input", e => {
    const list = e.target.value.split(",").map(s => s.trim()).filter(Boolean);
    if (list.length) m.immune = list; else delete m.immune;
  });
  $("inspMonHarmed").addEventListener("change", e => {
    if (e.target.value) m.harmedOnlyBy = e.target.value; else delete m.harmedOnlyBy;
  });
  $("inspSpellAdd").addEventListener("click", () => {
    const sp = $("inspSpellSel").value;
    const cnt = Math.max(1, Number($("inspSpellCnt").value) || 1);
    if (!sp) return;
    if (!m.spells) m.spells = {};
    m.spells[sp] = cnt;
    ctx.redraw(true);
  });
  $("inspSpellList").addEventListener("click", e => {
    const b = e.target.closest("button[data-rm-spell]");
    if (!b || !m.spells) return;
    delete m.spells[b.dataset.rmSpell];
    if (!Object.keys(m.spells).length) delete m.spells;
    ctx.redraw(true);
  });
  ctx.wireDelete();
}

function renderNoteInspector(body, title, selected, z, quest, meta, ctx) {
  const L = selected.letter;
  if (!z.notes) z.notes = {};
  if (!z.notes[L]) z.notes[L] = { kind: "treasure", text: "" };
  const n = z.notes[L];
  title.textContent = `Note ${L} (${selected.x},${selected.y})`;

  const noteOpts = meta.noteKinds.map(k => `<option value="${esc(k)}"${k === n.kind ? " selected" : ""}>${esc(k)}</option>`).join("");
  const allItems = [...(meta.items || []), ...Object.keys(quest.questItems || {})];
  const itemOpts = allItems.map(name => `<option value="${esc(name)}">${esc(name)}</option>`).join("");
  const monIds = allQuestMonsters(quest).map(m => m.id);
  const monOpts = `<option value="">(None)</option>` + monIds.map(id => `<option value="${esc(id)}"${id === n.monster ? " selected" : ""}>${esc(id)}</option>`).join("");

  const whenKind = n.when ? Object.keys(n.when)[0] || "" : "";
  const whenVal = whenKind ? (Array.isArray(n.when[whenKind]) ? n.when[whenKind].join(", ") : n.when[whenKind]) : "";
  const reqKilled = (n.requires && n.requires.killed) ? n.requires.killed.join(", ") : "";
  const effOpts = (meta.effects || []).map(k => `<option value="${esc(k)}">${esc(k)}</option>`).join("");
  const doRows = (n.do || []).length
    ? (n.do || []).map((e, i) =>
      `<div class="ed-note-row"><span>${esc(effectSummary(e))}</span><button type="button" data-rm-eff="${i}">&times;</button></div>`
    ).join("")
    : `<div class="ed-dim">No scripted effects.</div>`;
  const tr = n.trap || null;

  body.innerHTML = `<div class="ed-grid2">` +
    `<label>Kind <select id="inspNoteKind">${noteOpts}</select></label>` +
    `<label>Gold <input type="number" id="inspNoteGold" min="0" value="${n.gold || 0}"></label>` +
    `</div>` +
    `<label>Text <textarea id="inspNoteText" rows="2">${esc(n.text || "")}</textarea></label>` +
    `<label>Loot Items<div class="ed-row"><select id="inspNoteItemSel">${itemOpts}</select><button type="button" id="inspNoteItemAdd">+</button></div></label>` +
    `<div id="inspNoteItems">${chipListHtml(n.items || [], "data-rm-insp-item")}</div>` +
    `<div class="ed-grid2">` +
    `<label class="ed-chk"><input type="checkbox" id="inspNoteOnce"${n.once ? " checked" : ""}> Once only</label>` +
    `<label class="ed-chk"><input type="checkbox" id="inspNoteNoTreas"${n.noTreasure ? " checked" : ""}> No treasure</label>` +
    `</div>` +
    `<div class="ed-grid2">` +
    `<label>Linked Monster <select id="inspNoteMon">${monOpts}</select></label>` +
    `<label>Carry Item Name <input type="text" id="inspNoteCarry" value="${esc(n.item || "")}" placeholder="e.g. Royal Chest"></label>` +
    `</div>` +
    `<label>Requires Killed (ids) <input type="text" id="inspNoteReq" value="${esc(reqKilled)}" placeholder="m1, m2"></label>` +
    `<div class="ed-grid2">` +
    `<label>Trigger (when) <select id="inspWhenKind"><option value="">None</option>${(meta.whenKinds || []).map(k => `<option value="${k}"${k === whenKind ? " selected" : ""}>${k}</option>`).join("")}</select></label>` +
    `<label>Trigger Target <input type="text" id="inspWhenVal" value="${esc(whenVal)}" placeholder="door key / letter / ids"></label>` +
    `</div>` +
    `<label>Scripted Effects (do)<div class="ed-row"><select id="inspEffSel">${effOpts}</select><button type="button" id="inspEffAdd">+</button></div></label>` +
    `<div id="inspEffList">${doRows}</div>` +
    `<label class="ed-chk"><input type="checkbox" id="inspHasTrap"${tr ? " checked" : ""}> Trapped Chest</label>` +
    (tr ? `<div class="ed-sub">` +
      `<div class="ed-grid2"><label>Damage <input type="number" id="inspTrDmg" min="0" value="${tr.damage ?? 1}"></label>` +
      `<label class="ed-chk" style="margin-top:16px"><input type="checkbox" id="inspTrPois"${tr.poison ? " checked" : ""}> Poison</label></div>` +
      `<label>Trap Text <input type="text" id="inspTrText" value="${esc(tr.text || "")}"></label>` +
      `<label>Disarm Text <input type="text" id="inspTrDisarm" value="${esc(tr.disarmText || "")}"></label>` +
      `</div>` : "") +
    ctx.delBtn;

  $("inspNoteKind").addEventListener("change", e => { n.kind = e.target.value; ctx.syncNotesUI(); });
  $("inspNoteGold").addEventListener("change", e => {
    const g = Number(e.target.value) || 0;
    if (g > 0) n.gold = g; else delete n.gold;
    ctx.syncNotesUI();
  });
  $("inspNoteText").addEventListener("input", e => { n.text = e.target.value; ctx.syncNotesUI(); });
  $("inspNoteItemAdd").addEventListener("click", () => {
    const v = $("inspNoteItemSel").value;
    if (!v) return;
    if (!n.items) n.items = [];
    n.items.push(v);
    if (!n.text || !n.text.trim()) n.text = `You find ${v}!`;
    ctx.redraw(true);
  });
  $("inspNoteItems").addEventListener("click", e => {
    const b = e.target.closest("button[data-rm-insp-item]");
    if (!b || !n.items) return;
    n.items.splice(Number(b.dataset.rmInspItem), 1);
    if (!n.items.length) delete n.items;
    ctx.redraw(true);
  });
  $("inspNoteOnce").addEventListener("change", e => { if (e.target.checked) n.once = true; else delete n.once; });
  $("inspNoteNoTreas").addEventListener("change", e => { if (e.target.checked) n.noTreasure = true; else delete n.noTreasure; });
  $("inspNoteMon").addEventListener("change", e => { if (e.target.value) n.monster = e.target.value; else delete n.monster; });
  $("inspNoteCarry").addEventListener("input", e => { const v = e.target.value.trim(); if (v) n.item = v; else delete n.item; });
  $("inspNoteReq").addEventListener("input", e => {
    const ids = e.target.value.split(",").map(s => s.trim()).filter(Boolean);
    if (ids.length) n.requires = { killed: ids }; else delete n.requires;
  });
  const syncWhen = () => {
    const k = $("inspWhenKind").value, v = $("inspWhenVal").value.trim();
    if (!k) { delete n.when; return; }
    if (k === "killed") n.when = { killed: v.split(",").map(s => s.trim()).filter(Boolean) };
    else n.when = { [k]: v || L };
  };
  $("inspWhenKind").addEventListener("change", syncWhen);
  $("inspWhenVal").addEventListener("input", syncWhen);
  $("inspEffAdd").addEventListener("click", () => {
    const kind = $("inspEffSel").value;
    if (!kind) return;
    if (!n.do) n.do = [];
    n.do.push(buildDefaultEffect(kind, z, meta));
    ctx.redraw(true);
  });
  $("inspEffList").addEventListener("click", e => {
    const b = e.target.closest("button[data-rm-eff]");
    if (!b || !n.do) return;
    n.do.splice(Number(b.dataset.rmEff), 1);
    if (!n.do.length) delete n.do;
    ctx.redraw(true);
  });
  $("inspHasTrap").addEventListener("change", e => {
    if (e.target.checked) n.trap = { damage: 1, text: "A dart fires from the chest!" };
    else delete n.trap;
    ctx.redraw(true);
  });
  if (tr) {
    $("inspTrDmg").addEventListener("change", e => { tr.damage = Number(e.target.value) || 0; });
    $("inspTrPois").addEventListener("change", e => { if (e.target.checked) tr.poison = true; else delete tr.poison; });
    $("inspTrText").addEventListener("input", e => { tr.text = e.target.value; });
    $("inspTrDisarm").addEventListener("input", e => { const v = e.target.value.trim(); if (v) tr.disarmText = v; else delete tr.disarmText; });
  }
  ctx.wireDelete();
}

function renderInspector(selected, z, quest, meta, callbacks) {
  const card = $("inspectorCard"), title = $("inspectorTitle"), body = $("inspectorBody");
  if (!selected) {
    card.hidden = true;
    body.innerHTML = "";
    return;
  }
  card.hidden = false;
  const delBtn = `<button type="button" id="inspDelete" class="wide" style="color:var(--err)">Delete Selected</button>`;
  const wireDelete = () => {
    $("inspDelete").addEventListener("click", () => {
      deleteEntity(z, selected);
      callbacks.clearSelected();
      callbacks.redraw(true);
      callbacks.setMsg("Deleted selected item.");
    });
  };
  const ctx = { delBtn, wireDelete, ...callbacks };

  if (selected.kind === "monster") {
    renderMonsterInspector(body, title, selected.item, meta, ctx);
  } else if (selected.kind === "letter") {
    renderNoteInspector(body, title, selected, z, quest, meta, ctx);
  } else if (selected.kind === "door") {
    const d = selected.item;
    title.textContent = `Door: ${d.key}`;
    body.innerHTML = `<label class="ed-chk"><input type="checkbox" id="inspDoorFalse"${d.false ? " checked" : ""}> False door (cannot open)</label>` + delBtn;
    $("inspDoorFalse").addEventListener("change", e => { if (e.target.checked) d.false = true; else delete d.false; callbacks.redraw(false); });
    wireDelete();
  } else if (selected.kind === "secretDoor") {
    const d = selected.item;
    title.textContent = `Secret Door: ${d.key}`;
    body.innerHTML = `<label class="ed-chk"><input type="checkbox" id="inspSDNoSearch"${d.search === false ? " checked" : ""}> Event-only (cannot be found by searching)</label>` + delBtn;
    $("inspSDNoSearch").addEventListener("change", e => { if (e.target.checked) d.search = false; else delete d.search; callbacks.redraw(false); });
    wireDelete();
  } else if (selected.kind === "furniture") {
    const f = selected.item;
    title.textContent = `Furniture: ${f.id} (${f.x},${f.y})`;
    const furnOpts = meta.furniture.map(k => `<option value="${esc(k)}"${k === f.t ? " selected" : ""}>${esc(k)}</option>`).join("");
    body.innerHTML = `<label>Type <select id="inspFurnType">${furnOpts}</select></label>` +
      `<div class="ed-grid2"><label>W <input type="number" id="inspFurnW" min="1" max="4" value="${f.w || 1}"></label>` +
      `<label>H <input type="number" id="inspFurnH" min="1" max="4" value="${f.h || 1}"></label></div>` +
      `<label>Linked Note Letter <input type="text" id="inspFurnNote" maxlength="2" value="${esc(f.note || "")}" placeholder="Optional"></label>` +
      `<button type="button" id="inspFurnLoot" class="brass wide">${f.note ? `Edit Loot Note (${esc(f.note)})` : "Add / Edit Chest Loot"}</button>` +
      delBtn;
    $("inspFurnType").addEventListener("change", e => { f.t = e.target.value; callbacks.redraw(false); });
    $("inspFurnW").addEventListener("change", e => { f.w = Number(e.target.value) || 1; selected.w = f.w; callbacks.redraw(false); });
    $("inspFurnH").addEventListener("change", e => { f.h = Number(e.target.value) || 1; selected.h = f.h; callbacks.redraw(false); });
    $("inspFurnNote").addEventListener("input", e => { const v = e.target.value.trim().toUpperCase(); if (v) f.note = v; else delete f.note; });
    $("inspFurnLoot").addEventListener("click", () => {
      const L = ensureFurnitureLootNote(z, f);
      callbacks.selectEntity({ kind: "letter", letter: L, item: z.notes[L], x: f.x, y: f.y, w: 1, h: 1 });
      callbacks.setMsg(`Editing loot note ${L} for ${f.t}.`);
    });
    wireDelete();
  } else if (selected.kind === "transition") {
    const tr = selected.item;
    title.textContent = `Transition: ${tr.id} (${tr.x},${tr.y})`;
    const zOpts = zoneIds(quest).map(id => `<option value="${esc(id)}"${id === tr.toZone ? " selected" : ""}>${esc(id)}</option>`).join("");
    const trKinds = meta.transitionKinds.map(k => `<option value="${esc(k)}"${k === tr.kind ? " selected" : ""}>${esc(k)}</option>`).join("");
    const dest = (tr.to && tr.to[0]) || [1, 1];
    body.innerHTML = `<label>Target Zone <select id="inspTrZone">${zOpts}</select></label>` +
      `<div class="ed-grid2"><label>To X <input type="number" id="inspTrX" min="0" value="${dest[0]}"></label>` +
      `<label>To Y <input type="number" id="inspTrY" min="0" value="${dest[1]}"></label></div>` +
      `<label>Kind <select id="inspTrKind">${trKinds}</select></label>` +
      `<label>Label <input type="text" id="inspTrLabel" value="${esc(tr.label || "")}"></label>` +
      delBtn;
    $("inspTrZone").addEventListener("change", e => { tr.toZone = e.target.value; callbacks.redraw(false); });
    const setDest = () => { tr.to = [[Number($("inspTrX").value) || 0, Number($("inspTrY").value) || 0]]; };
    $("inspTrX").addEventListener("change", setDest);
    $("inspTrY").addEventListener("change", setDest);
    $("inspTrKind").addEventListener("change", e => { tr.kind = e.target.value; callbacks.redraw(false); });
    $("inspTrLabel").addEventListener("input", e => { tr.label = e.target.value; });
    wireDelete();
  } else if (selected.kind === "trap") {
    const tp = selected.item;
    title.textContent = `Trap (${tp.x},${tp.y})`;
    const isChest = !!tp.note;
    body.innerHTML = `<label>Kind <select id="inspTrapKind">` +
      ["pit", "spear", "block", "chest"].map(k => `<option value="${k}"${(isChest ? "chest" : tp.kind) === k ? " selected" : ""}>${k}</option>`).join("") +
      `</select></label>` +
      (isChest ? `<label>Chest Note Letter <input type="text" id="inspTrapNote" maxlength="2" value="${esc(tp.note || "")}"></label>` : "") +
      (tp.kind === "block" && !isChest ? `<label class="ed-chk"><input type="checkbox" id="inspTrapAuto"${tp.auto ? " checked" : ""}> Auto-drop behind party (Quest 12)</label>` : "") +
      delBtn;
    $("inspTrapKind").addEventListener("change", e => {
      if (e.target.value === "chest") { delete tp.kind; delete tp.auto; tp.note = tp.note || "A"; }
      else { delete tp.note; tp.kind = e.target.value; if (tp.kind !== "block") delete tp.auto; }
      callbacks.redraw(true);
    });
    if ($("inspTrapNote")) $("inspTrapNote").addEventListener("input", e => { tp.note = e.target.value.trim().toUpperCase(); });
    if ($("inspTrapAuto")) $("inspTrapAuto").addEventListener("change", e => { if (e.target.checked) tp.auto = true; else delete tp.auto; });
    wireDelete();
  } else if (selected.kind === "blocked") {
    title.textContent = `Blocked (${selected.x},${selected.y})`;
    body.innerHTML = `<div class="ed-dim">Blocked rubble square (${esc(selected.item.id)}).</div>` + delBtn;
    wireDelete();
  }
}

export { chipListHtml, renderInspector };
