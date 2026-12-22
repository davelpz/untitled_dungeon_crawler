// editor/main.js: Visual Quest Editor entry point (Phase 4 of issue #24).
// Connects the SVG canvas, tool palette, zone manager, metadata form, procedural generator panel,
// live server validation, save/load/import/export, and Playtest button.

import { hitTest, renderCanvas } from "./canvas.js";
import {
  activeZone,
  addZone,
  blankQuest,
  clearHeroStarts,
  deleteEntity,
  deleteZone,
  ensureFurnitureLootNote,
  ensureLayout,
  eraseAt,
  findEntityAt,
  isMultiZone,
  placeFurniture,
  placeLetterNote,
  placeMonster,
  placeTrap,
  placeTransition,
  resizeZone,
  setCellRock,
  setCellRoom,
  setCellVoid,
  setHeroStart,
  setStairs,
  toggleBlocked,
  toggleEdge,
  zoneIds,
} from "./model.js";

const $ = id => document.getElementById(id);

let meta = {
  furniture: ["chest", "table", "bookcase", "tomb", "throne", "weapons_rack"],
  themes: ["dungeon", "cavern", "crypt", "outdoor"],
  styles: ["classic", "open", "cavern"],
  difficulties: ["easy", "normal", "hard"],
  winModes: ["boss", "clear"],
  noteKinds: ["treasure", "event", "rule", "monster", "trap", "secret", "search", "carry"],
  transitionKinds: ["stairs", "portal", "gate"],
  monsters: { goblin: { name: "Goblin", abbr: "Go" }, orc: { name: "Orc", abbr: "Or" } },
  items: ["Potion of Healing", "Heroic Brew"],
};

let quest = blankQuest();
let currentZoneId = "main";
let currentTool = "room";
let dragging = false;
let selected = null;

const toolState = {
  roomId: "R1",
  startSlot: 0,
  monsterType: "goblin",
  monsterName: "",
  furnType: "chest",
  furnW: 1,
  furnH: 1,
  trapKind: "pit",
  trToZone: "",
  trToX: 1,
  trToY: 1,
  trKind: "stairs",
  trLabel: "",
  letter: "A",
  noteKind: "treasure",
  noteGold: 100,
  noteItems: [],
  noteText: "You find 100 gold coins!",
};

function setMsg(text) {
  $("edMsg").textContent = text;
}

function fillSelect(sel, items, value) {
  sel.innerHTML = items.map(([val, label]) => `<option value="${val}">${label}</option>`).join("");
  if (value != null && items.some(([v]) => String(v) === String(value))) sel.value = String(value);
}

function syncZoneUI() {
  const ids = zoneIds(quest);
  if (!ids.includes(currentZoneId)) currentZoneId = ids[0];
  fillSelect($("zoneSelect"), ids.map(id => [id, isMultiZone(quest) ? `${id} (${quest.zones[id].name || id})` : "Single Zone"]), currentZoneId);
  $("btnDelZone").disabled = !isMultiZone(quest) || ids.length <= 1;

  const z = activeZone(quest, currentZoneId);
  const lay = ensureLayout(z);
  $("zoneW").value = String(lay.width);
  $("zoneH").value = String(lay.height);
  $("zoneName").value = z.name || currentZoneId;
  $("zoneName").disabled = !isMultiZone(quest);
  $("zoneTheme").value = lay.theme || "dungeon";
}

function syncMetaUI() {
  $("qId").value = String(quest.id ?? 100);
  $("qName").value = quest.name || "";
  $("qGoal").value = quest.goal || "";
  $("qParchment").value = quest.parchment || "";
  if (quest.wandering) $("qWandering").value = quest.wandering;
  const w = quest.win;
  if (!w) $("qWinMode").value = "none";
  else if (!Array.isArray(w) && w.killed === "all") $("qWinMode").value = "clear";
  else $("qWinMode").value = "boss";
  const rew = Array.isArray(quest.reward) ? quest.reward[0] : quest.reward;
  $("qRewardGold").value = String((rew && rew.gold) || 0);
}

function syncNotesUI() {
  const z = activeZone(quest, currentZoneId);
  const box = $("notesList");
  const entries = Object.entries(z.notes || {});
  if (!entries.length) {
    box.innerHTML = `<div style="color:var(--ink-dim)">No notes in this zone. Use the Letter / Note tool to add one.</div>`;
    return;
  }
  box.innerHTML = entries.map(([L, n]) => {
    const extras = [n.kind, n.gold ? `${n.gold}g` : "", ...(n.items || [])].filter(Boolean).join(", ");
    return `<div class="ed-note-row"><div><strong>${L}</strong> (${extras}): ${n.text || ""}</div>` +
      `<button type="button" data-del-note="${L}" title="Delete note">&times;</button></div>`;
  }).join("");
}

function itemChipsHtml(items, attr) {
  if (!items || !items.length) return `<div style="color:var(--ink-dim);font-size:11px">No items attached.</div>`;
  return items.map((name, i) =>
    `<div class="ed-note-row"><span>${name}</span><button type="button" ${attr}="${i}" title="Remove item">&times;</button></div>`
  ).join("");
}

function renderToolOptions() {
  const box = $("toolOptions");
  const monOpts = Object.entries(meta.monsters).map(([id, m]) => `<option value="${id}"${id === toolState.monsterType ? " selected" : ""}>${m.name}</option>`).join("");
  const furnOpts = meta.furniture.map(f => `<option value="${f}"${f === toolState.furnType ? " selected" : ""}>${f}</option>`).join("");
  const noteOpts = meta.noteKinds.map(k => `<option value="${k}"${k === toolState.noteKind ? " selected" : ""}>${k}</option>`).join("");
  const trKinds = meta.transitionKinds.map(k => `<option value="${k}"${k === toolState.trKind ? " selected" : ""}>${k}</option>`).join("");
  const otherZones = zoneIds(quest).filter(id => id !== currentZoneId);
  if (!toolState.trToZone || !otherZones.includes(toolState.trToZone)) toolState.trToZone = otherZones[0] || currentZoneId;
  const zOpts = zoneIds(quest).map(id => `<option value="${id}"${id === toolState.trToZone ? " selected" : ""}>${id}</option>`).join("");

  if (currentTool === "room") {
    box.innerHTML = `<label>Room ID <input type="text" id="optRoomId" value="${toolState.roomId}"></label>`;
    $("optRoomId").addEventListener("input", e => { toolState.roomId = e.target.value.trim() || "R1"; });
  } else if (currentTool === "start") {
    const z = activeZone(quest, currentZoneId);
    const placed = (z.start || []).length;
    const slotOpts = [0, 1, 2, 3].map(i => {
      const p = (z.start || [])[i];
      const suffix = p ? ` (${p[0]},${p[1]})` : "";
      return `<option value="${i}"${i === toolState.startSlot ? " selected" : ""}>Hero ${i + 1} (S${i + 1})${suffix}</option>`;
    }).join("");
    box.innerHTML = `<label>Hero Slot <select id="optStartSlot">${slotOpts}</select></label>` +
      `<div style="color:var(--ink-dim);font-size:11px">${placed}/4 custom start squares set. Click map to place (auto-advances S1-S4).</div>` +
      `<button type="button" id="optClearStarts" class="wide">Use Stairs Instead (Clear)</button>`;
    $("optStartSlot").addEventListener("change", e => { toolState.startSlot = Number(e.target.value) || 0; });
    $("optClearStarts").addEventListener("click", () => {
      clearHeroStarts(activeZone(quest, currentZoneId));
      toolState.startSlot = 0;
      renderToolOptions();
      redraw();
      setMsg("Cleared custom hero starts (heroes will start on the stairs).");
    });
  } else if (currentTool === "monster") {
    box.innerHTML = `<label>Monster <select id="optMonType">${monOpts}</select></label>` +
      `<label>Boss Name (optional) <input type="text" id="optMonName" value="${toolState.monsterName}" placeholder="e.g. Verag"></label>`;
    $("optMonType").addEventListener("change", e => { toolState.monsterType = e.target.value; });
    $("optMonName").addEventListener("input", e => { toolState.monsterName = e.target.value; });
  } else if (currentTool === "furniture") {
    box.innerHTML = `<label>Type <select id="optFurnType">${furnOpts}</select></label>` +
      `<div class="ed-grid2"><label>W <input type="number" id="optFurnW" min="1" max="4" value="${toolState.furnW}"></label>` +
      `<label>H <input type="number" id="optFurnH" min="1" max="4" value="${toolState.furnH}"></label></div>`;
    $("optFurnType").addEventListener("change", e => { toolState.furnType = e.target.value; });
    $("optFurnW").addEventListener("change", e => { toolState.furnW = Number(e.target.value) || 1; });
    $("optFurnH").addEventListener("change", e => { toolState.furnH = Number(e.target.value) || 1; });
  } else if (currentTool === "trap") {
    box.innerHTML = `<label>Trap Kind <select id="optTrapKind">` +
      ["pit", "spear", "block"].map(k => `<option value="${k}"${k === toolState.trapKind ? " selected" : ""}>${k}</option>`).join("") +
      `</select></label>`;
    $("optTrapKind").addEventListener("change", e => { toolState.trapKind = e.target.value; });
  } else if (currentTool === "transition") {
    box.innerHTML = `<label>Target Zone <select id="optTrZone">${zOpts}</select></label>` +
      `<div class="ed-grid2"><label>To X <input type="number" id="optTrX" min="0" value="${toolState.trToX}"></label>` +
      `<label>To Y <input type="number" id="optTrY" min="0" value="${toolState.trToY}"></label></div>` +
      `<label>Kind <select id="optTrKind">${trKinds}</select></label>` +
      `<label>Label <input type="text" id="optTrLabel" value="${toolState.trLabel}" placeholder="Descend to Crypt"></label>`;
    $("optTrZone").addEventListener("change", e => { toolState.trToZone = e.target.value; });
    $("optTrX").addEventListener("change", e => { toolState.trToX = Number(e.target.value) || 0; });
    $("optTrY").addEventListener("change", e => { toolState.trToY = Number(e.target.value) || 0; });
    $("optTrKind").addEventListener("change", e => { toolState.trKind = e.target.value; });
    $("optTrLabel").addEventListener("input", e => { toolState.trLabel = e.target.value; });
  } else if (currentTool === "letter") {
    const itemOpts = (meta.items || []).map(name => `<option value="${name}">${name}</option>`).join("");
    box.innerHTML = `<div class="ed-grid2"><label>Letter <input type="text" id="optLetter" maxlength="2" value="${toolState.letter}"></label>` +
      `<label>Kind <select id="optNoteKind">${noteOpts}</select></label></div>` +
      `<label>Gold <input type="number" id="optNoteGold" min="0" value="${toolState.noteGold}"></label>` +
      `<label>Add Item<div class="ed-row"><select id="optNoteItemSel">${itemOpts}</select><button type="button" id="optNoteItemAdd">+</button></div></label>` +
      `<div id="optNoteItems">${itemChipsHtml(toolState.noteItems, "data-rm-tool-item")}</div>` +
      `<label>Text <textarea id="optNoteText" rows="2">${toolState.noteText}</textarea></label>`;
    $("optLetter").addEventListener("input", e => { toolState.letter = e.target.value.toUpperCase(); });
    $("optNoteKind").addEventListener("change", e => { toolState.noteKind = e.target.value; });
    $("optNoteGold").addEventListener("change", e => { toolState.noteGold = Number(e.target.value) || 0; });
    $("optNoteItemAdd").addEventListener("click", () => {
      const v = $("optNoteItemSel").value;
      if (v) { toolState.noteItems.push(v); renderToolOptions(); }
    });
    $("optNoteItems").addEventListener("click", e => {
      const b = e.target.closest("button[data-rm-tool-item]");
      if (b) { toolState.noteItems.splice(Number(b.dataset.rmToolItem), 1); renderToolOptions(); }
    });
    $("optNoteText").addEventListener("input", e => { toolState.noteText = e.target.value; });
  } else {
    box.innerHTML = `<div style="color:var(--ink-dim);font-size:11px">Click or drag on the map to apply <strong>${currentTool}</strong>.</div>`;
  }
}

function renderInspector() {
  const card = $("inspectorCard"), title = $("inspectorTitle"), body = $("inspectorBody");
  if (!selected) {
    card.hidden = true;
    body.innerHTML = "";
    return;
  }
  const z = activeZone(quest, currentZoneId);
  card.hidden = false;

  const delBtn = `<button type="button" id="inspDelete" class="wide" style="color:var(--err)">Delete Selected</button>`;
  const wireDelete = () => {
    $("inspDelete").addEventListener("click", () => {
      deleteEntity(z, selected);
      selected = null;
      redraw();
      setMsg("Deleted selected item.");
    });
  };

  if (selected.kind === "monster") {
    const m = selected.item;
    title.textContent = `Monster: ${m.id} (${m.x},${m.y})`;
    const monOpts = Object.entries(meta.monsters)
      .map(([id, info]) => `<option value="${id}"${id === m.t ? " selected" : ""}>${info.name}</option>`).join("");
    body.innerHTML = `<label>Type <select id="inspMonType">${monOpts}</select></label>` +
      `<label>Boss Name <input type="text" id="inspMonName" value="${m.name || ""}" placeholder="Optional boss name"></label>` +
      `<div class="ed-grid2">` +
      `<label>HP Override <input type="number" id="inspMonHp" min="1" value="${m.hp ?? ""}" placeholder="default"></label>` +
      `<label>Armor Override <input type="number" id="inspMonArm" min="0" value="${m.armor ?? ""}" placeholder="default"></label>` +
      `<label>Accuracy Override <input type="number" id="inspMonAcc" value="${m.accuracy ?? ""}" placeholder="default"></label>` +
      `<label>Power (d6) Override <input type="number" id="inspMonPwr" min="1" value="${m.power ?? ""}" placeholder="default"></label>` +
      `</div>` +
      `<label style="flex-direction:row;align-items:center;gap:6px"><input type="checkbox" id="inspMonTitled" style="width:auto"${m.titled ? " checked" : ""}> Titled ("the Witch Lord")</label>` +
      delBtn;
    $("inspMonType").addEventListener("change", e => { m.t = e.target.value; redraw(false); });
    $("inspMonName").addEventListener("input", e => {
      const v = e.target.value.trim();
      if (v) m.name = v; else { delete m.name; delete m.titled; $("inspMonTitled").checked = false; }
      redraw(false);
    });
    const setOptInt = (elId, key) => $(elId).addEventListener("change", e => {
      const raw = e.target.value.trim();
      if (raw === "") delete m[key];
      else m[key] = Number(raw);
    });
    setOptInt("inspMonHp", "hp");
    setOptInt("inspMonArm", "armor");
    setOptInt("inspMonAcc", "accuracy");
    setOptInt("inspMonPwr", "power");
    $("inspMonTitled").addEventListener("change", e => {
      if (e.target.checked && m.name) m.titled = true;
      else { delete m.titled; e.target.checked = false; }
    });
    wireDelete();
  } else if (selected.kind === "furniture") {
    const f = selected.item;
    title.textContent = `Furniture: ${f.id} (${f.x},${f.y})`;
    const furnOpts = meta.furniture.map(k => `<option value="${k}"${k === f.t ? " selected" : ""}>${k}</option>`).join("");
    body.innerHTML = `<label>Type <select id="inspFurnType">${furnOpts}</select></label>` +
      `<div class="ed-grid2"><label>W <input type="number" id="inspFurnW" min="1" max="4" value="${f.w || 1}"></label>` +
      `<label>H <input type="number" id="inspFurnH" min="1" max="4" value="${f.h || 1}"></label></div>` +
      `<label>Linked Note Letter <input type="text" id="inspFurnNote" maxlength="2" value="${f.note || ""}" placeholder="Optional"></label>` +
      `<button type="button" id="inspFurnLoot" class="brass wide">${f.note ? `Edit Loot Note (${f.note})` : "Add / Edit Chest Loot"}</button>` +
      delBtn;
    $("inspFurnType").addEventListener("change", e => { f.t = e.target.value; redraw(false); });
    $("inspFurnW").addEventListener("change", e => { f.w = Number(e.target.value) || 1; selected.w = f.w; redraw(false); });
    $("inspFurnH").addEventListener("change", e => { f.h = Number(e.target.value) || 1; selected.h = f.h; redraw(false); });
    $("inspFurnNote").addEventListener("input", e => {
      const v = e.target.value.trim().toUpperCase();
      if (v) f.note = v; else delete f.note;
    });
    $("inspFurnLoot").addEventListener("click", () => {
      const L = ensureFurnitureLootNote(z, f);
      selected = { kind: "letter", letter: L, item: z.notes[L], x: f.x, y: f.y, w: 1, h: 1 };
      redraw();
      setMsg(`Editing loot note ${L} for ${f.t}.`);
    });
    wireDelete();
  } else if (selected.kind === "transition") {
    const tr = selected.item;
    title.textContent = `Transition: ${tr.id} (${tr.x},${tr.y})`;
    const zOpts = zoneIds(quest).map(id => `<option value="${id}"${id === tr.toZone ? " selected" : ""}>${id}</option>`).join("");
    const trKinds = meta.transitionKinds.map(k => `<option value="${k}"${k === tr.kind ? " selected" : ""}>${k}</option>`).join("");
    const dest = (tr.to && tr.to[0]) || [1, 1];
    body.innerHTML = `<label>Target Zone <select id="inspTrZone">${zOpts}</select></label>` +
      `<div class="ed-grid2"><label>To X <input type="number" id="inspTrX" min="0" value="${dest[0]}"></label>` +
      `<label>To Y <input type="number" id="inspTrY" min="0" value="${dest[1]}"></label></div>` +
      `<label>Kind <select id="inspTrKind">${trKinds}</select></label>` +
      `<label>Label <input type="text" id="inspTrLabel" value="${tr.label || ""}"></label>` +
      delBtn;
    $("inspTrZone").addEventListener("change", e => { tr.toZone = e.target.value; redraw(false); });
    const setDest = () => { tr.to = [[Number($("inspTrX").value) || 0, Number($("inspTrY").value) || 0]]; };
    $("inspTrX").addEventListener("change", setDest);
    $("inspTrY").addEventListener("change", setDest);
    $("inspTrKind").addEventListener("change", e => { tr.kind = e.target.value; redraw(false); });
    $("inspTrLabel").addEventListener("input", e => { tr.label = e.target.value; });
    wireDelete();
  } else if (selected.kind === "trap") {
    const tp = selected.item;
    title.textContent = `Trap (${tp.x},${tp.y})`;
    body.innerHTML = `<label>Kind <select id="inspTrapKind">` +
      ["pit", "spear", "block"].map(k => `<option value="${k}"${k === tp.kind ? " selected" : ""}>${k}</option>`).join("") +
      `</select></label>` + delBtn;
    $("inspTrapKind").addEventListener("change", e => { tp.kind = e.target.value; redraw(false); });
    wireDelete();
  } else if (selected.kind === "letter") {
    const L = selected.letter;
    if (!z.notes) z.notes = {};
    if (!z.notes[L]) z.notes[L] = { kind: "treasure", text: "" };
    const n = z.notes[L];
    title.textContent = `Note ${L} (${selected.x},${selected.y})`;
    const noteOpts = meta.noteKinds.map(k => `<option value="${k}"${k === n.kind ? " selected" : ""}>${k}</option>`).join("");
    const itemOpts = (meta.items || []).map(name => `<option value="${name}">${name}</option>`).join("");
    body.innerHTML = `<label>Kind <select id="inspNoteKind">${noteOpts}</select></label>` +
      `<label>Gold <input type="number" id="inspNoteGold" min="0" value="${n.gold || 0}"></label>` +
      `<label>Add Item<div class="ed-row"><select id="inspNoteItemSel">${itemOpts}</select><button type="button" id="inspNoteItemAdd">+</button></div></label>` +
      `<div id="inspNoteItems">${itemChipsHtml(n.items || [], "data-rm-insp-item")}</div>` +
      `<label>Text <textarea id="inspNoteText" rows="3">${n.text || ""}</textarea></label>` + delBtn;
    $("inspNoteKind").addEventListener("change", e => { n.kind = e.target.value; syncNotesUI(); });
    $("inspNoteGold").addEventListener("change", e => {
      const g = Number(e.target.value) || 0;
      if (g > 0) n.gold = g; else delete n.gold;
      syncNotesUI();
    });
    $("inspNoteItemAdd").addEventListener("click", () => {
      const v = $("inspNoteItemSel").value;
      if (!v) return;
      if (!n.items) n.items = [];
      n.items.push(v);
      if (!n.text || !n.text.trim()) n.text = `You find ${v}!`;
      renderInspector();
      syncNotesUI();
    });
    $("inspNoteItems").addEventListener("click", e => {
      const b = e.target.closest("button[data-rm-insp-item]");
      if (!b || !n.items) return;
      n.items.splice(Number(b.dataset.rmInspItem), 1);
      if (!n.items.length) delete n.items;
      renderInspector();
      syncNotesUI();
    });
    $("inspNoteText").addEventListener("input", e => { n.text = e.target.value; syncNotesUI(); });
    wireDelete();
  } else if (selected.kind === "blocked") {
    title.textContent = `Blocked (${selected.x},${selected.y})`;
    body.innerHTML = `<div style="color:var(--ink-dim);font-size:12px">Blocked rubble square (${selected.item.id}).</div>` + delBtn;
    wireDelete();
  }
}

function redraw(refreshInspector = true) {
  const z = activeZone(quest, currentZoneId);
  renderCanvas($("edCanvas"), z, meta.monsters, selected);
  if (refreshInspector) renderInspector();
  syncNotesUI();
}

function syncAll() {
  syncZoneUI();
  syncMetaUI();
  renderToolOptions();
  redraw();
}

function applyToolAt(hit, isDrag) {
  const z = activeZone(quest, currentZoneId);
  if (hit.kind === "edge") {
    if (!isDrag) toggleEdge(z, currentTool, hit.d, hit.x, hit.y);
  } else {
    const { x, y } = hit;
    if (currentTool === "select") {
      if (!isDrag) {
        selected = findEntityAt(z, x, y);
        setMsg(selected ? `Selected ${selected.kind} at ${x},${y}.` : `Nothing placed at ${x},${y}.`);
      }
    } else if (currentTool === "room") setCellRoom(z, x, y, toolState.roomId);
    else if (currentTool === "corridor") setCellRoom(z, x, y, null);
    else if (currentTool === "void") setCellVoid(z, x, y, true);
    else if (currentTool === "rock") setCellRock(z, x, y, true);
    else if (currentTool === "erase") { setCellVoid(z, x, y, false); eraseAt(z, x, y); }
    else if (!isDrag) {
      if (currentTool === "stairs") setStairs(z, x, y);
      else if (currentTool === "start") {
        setHeroStart(z, toolState.startSlot, x, y);
        toolState.startSlot = (toolState.startSlot + 1) % 4;
        renderToolOptions();
      } else if (currentTool === "monster") placeMonster(z, x, y, toolState.monsterType, toolState.monsterName);
      else if (currentTool === "furniture") placeFurniture(z, x, y, toolState.furnType, toolState.furnW, toolState.furnH);
      else if (currentTool === "blocked") toggleBlocked(z, x, y);
      else if (currentTool === "trap") placeTrap(z, x, y, toolState.trapKind);
      else if (currentTool === "transition") placeTransition(z, x, y, toolState.trToZone, toolState.trToX, toolState.trToY, toolState.trKind, toolState.trLabel);
      else if (currentTool === "letter") placeLetterNote(z, x, y, toolState.letter, toolState.noteKind, toolState.noteGold, toolState.noteText, toolState.noteItems);
    }
  }
  redraw();
}

async function runValidate() {
  const res = await fetch("/api/editor/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ quest }),
  });
  const data = await res.json();
  const sum = $("valSummary"), list = $("valErrors");
  if (data.ok) {
    sum.className = "ed-val ok";
    sum.textContent = data.solvable ? "Valid & Solvable!" : "Valid (check reachability)";
    list.innerHTML = "";
  } else {
    sum.className = "ed-val err";
    sum.textContent = `${data.errors.length} validation error(s)`;
    list.innerHTML = data.errors.map(e => `<li>${e}</li>`).join("");
  }
  return data;
}

async function refreshQuestList() {
  const res = await fetch("/api/editor/quests");
  const data = await res.json();
  const sel = $("loadSelect");
  sel.innerHTML = `<option value="">Load quest...</option>` +
    (data.quests || []).map(q => `<option value="${q.path}">[${q.folder}] Q${q.id ?? "?"}: ${q.name}</option>`).join("");
}

function wireEvents() {
  const canvas = $("edCanvas");
  canvas.addEventListener("pointerdown", e => {
    const z = activeZone(quest, currentZoneId), lay = ensureLayout(z);
    dragging = true;
    applyToolAt(hitTest(canvas, e.clientX, e.clientY, lay.width, lay.height, currentTool), false);
  });
  canvas.addEventListener("pointermove", e => {
    const z = activeZone(quest, currentZoneId), lay = ensureLayout(z);
    const hit = hitTest(canvas, e.clientX, e.clientY, lay.width, lay.height, currentTool);
    $("edCoords").textContent = hit.kind === "edge" ? `Edge: ${hit.d}:${hit.x}:${hit.y}` : `Cell: ${hit.x},${hit.y}`;
    if (dragging) applyToolAt(hit, true);
  });
  window.addEventListener("pointerup", () => { dragging = false; });

  $("toolPalette").addEventListener("click", e => {
    const btn = e.target.closest("button[data-tool]");
    if (!btn) return;
    currentTool = btn.dataset.tool;
    for (const b of $("toolPalette").querySelectorAll("button")) b.classList.toggle("on", b === btn);
    renderToolOptions();
  });

  $("zoneSelect").addEventListener("change", e => { currentZoneId = e.target.value; selected = null; syncAll(); });
  $("btnAddZone").addEventListener("click", () => { currentZoneId = addZone(quest); selected = null; syncAll(); setMsg(`Added ${currentZoneId}.`); });
  $("btnDelZone").addEventListener("click", () => {
    const next = deleteZone(quest, currentZoneId);
    if (next) { currentZoneId = next; selected = null; syncAll(); setMsg("Zone removed."); }
  });
  const onResize = () => {
    resizeZone(activeZone(quest, currentZoneId), $("zoneW").value, $("zoneH").value);
    redraw();
  };
  $("zoneW").addEventListener("change", onResize);
  $("zoneH").addEventListener("change", onResize);
  $("zoneName").addEventListener("input", e => {
    if (isMultiZone(quest)) { activeZone(quest, currentZoneId).name = e.target.value; syncZoneUI(); }
  });
  $("zoneTheme").addEventListener("change", e => { ensureLayout(activeZone(quest, currentZoneId)).theme = e.target.value; });

  $("qId").addEventListener("change", e => { quest.id = Number(e.target.value) || 100; });
  $("qName").addEventListener("input", e => { quest.name = e.target.value; });
  $("qGoal").addEventListener("input", e => { quest.goal = e.target.value; });
  $("qParchment").addEventListener("input", e => { quest.parchment = e.target.value; });
  $("qWandering").addEventListener("change", e => { quest.wandering = e.target.value; });
  $("qWinMode").addEventListener("change", e => {
    const v = e.target.value;
    if (v === "none") delete quest.win;
    else if (v === "clear") quest.win = { killed: "all", home: false };
    else {
      const z = activeZone(quest, currentZoneId);
      const boss = (z.monsters || []).find(m => m.name) || (z.monsters || [])[0];
      quest.win = boss ? { killed: [boss.id], home: false } : { killed: "all", home: false };
    }
  });
  $("qRewardGold").addEventListener("change", e => {
    const g = Number(e.target.value) || 0;
    if (g > 0) quest.reward = { gold: g, split: true };
    else delete quest.reward;
  });

  $("notesList").addEventListener("click", e => {
    const btn = e.target.closest("button[data-del-note]");
    if (!btn) return;
    const z = activeZone(quest, currentZoneId), L = btn.dataset.delNote;
    if (z.notes) delete z.notes[L];
    if (z.letters) delete z.letters[L];
    redraw();
  });

  $("btnNew").addEventListener("click", () => { quest = blankQuest(); currentZoneId = "main"; selected = null; syncAll(); setMsg("Created blank quest."); });
  $("btnValidate").addEventListener("click", () => { runValidate(); });

  $("btnGenerate").addEventListener("click", async () => {
    setMsg("Generating...");
    const res = await fetch("/api/editor/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        seed: Number($("genSeed").value) || 1,
        floors: Number($("genFloors").value) || 1,
        width: Number($("genW").value) || 18,
        height: Number($("genH").value) || 14,
        roomCount: Number($("genRooms").value) || 6,
        style: $("genStyle").value,
        theme: $("genTheme").value,
        difficulty: $("genDiff").value,
        questId: Number($("qId").value) || 100,
      }),
    });
    const data = await res.json();
    if (!data.ok) { setMsg("Generate error: " + data.error); return; }
    quest = data.quest;
    currentZoneId = zoneIds(quest)[0];
    selected = null;
    syncAll();
    await runValidate();
    setMsg(`Generated "${quest.name}" (seed ${$("genSeed").value}).`);
  });

  $("loadSelect").addEventListener("change", async e => {
    const path = e.target.value;
    if (!path) return;
    const res = await fetch(`/api/editor/quest?path=${encodeURIComponent(path)}`);
    const data = await res.json();
    if (!data.ok) { setMsg("Load failed: " + data.error); return; }
    quest = data.quest;
    currentZoneId = zoneIds(quest)[0];
    selected = null;
    $("saveFilename").value = path.split("/").pop() || "";
    syncAll();
    await runValidate();
    setMsg(`Loaded ${path}.`);
  });

  $("btnSave").addEventListener("click", async () => {
    const val = await runValidate();
    if (!val.ok) { setMsg("Fix validation errors before saving."); return; }
    const res = await fetch("/api/editor/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: $("saveFilename").value || quest.name, quest }),
    });
    const data = await res.json();
    if (!data.ok) { setMsg("Save failed: " + (data.error || (data.errors || []).join("; "))); return; }
    setMsg(`Saved to data/quests/${data.path}`);
    await refreshQuestList();
  });

  $("btnPlaytest").addEventListener("click", async () => {
    const val = await runValidate();
    if (!val.ok) { setMsg("Fix validation errors before playtesting."); return; }
    const res = await fetch("/api/editor/playtest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quest }),
    });
    const data = await res.json();
    if (!data.ok) { setMsg("Playtest failed: " + (data.error || "")); return; }
    window.location.href = data.url || "/";
  });

  $("btnExport").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(quest, null, 2) + "\n"], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = ($("saveFilename").value.trim() || `quest_${quest.id || 100}.json`).replace(/\.json$/i, "") + ".json";
    a.click();
    URL.revokeObjectURL(a.href);
  });

  $("btnImport").addEventListener("click", () => $("fileImport").click());
  $("fileImport").addEventListener("change", async e => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      quest = JSON.parse(await file.text());
      currentZoneId = zoneIds(quest)[0];
      $("saveFilename").value = file.name;
      syncAll();
      await runValidate();
      setMsg(`Imported ${file.name}.`);
    } catch (err) {
      setMsg("Invalid JSON: " + err.message);
    }
    e.target.value = "";
  });
}

async function init() {
  try {
    const res = await fetch("/api/editor/meta");
    if (res.ok) meta = { ...meta, ...(await res.json()) };
  } catch (e) { /* use fallback meta */ }

  fillSelect($("zoneTheme"), meta.themes.map(t => [t, t]), "dungeon");
  fillSelect($("genTheme"), meta.themes.map(t => [t, t]), "dungeon");
  fillSelect($("genStyle"), meta.styles.map(s => [s, s]), "classic");
  fillSelect($("genDiff"), meta.difficulties.map(d => [d, d]), "normal");
  fillSelect($("qWandering"), Object.entries(meta.monsters).map(([id, m]) => [id, m.name]), "goblin");

  wireEvents();
  syncAll();
  await refreshQuestList();
  await runValidate();
}

init();
