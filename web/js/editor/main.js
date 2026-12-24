// editor/main.js: Visual Quest Editor entry point (Phase 4 & issue #25).
// Coordinates the SVG canvas, tool palette, zone manager, entity Inspector (inspector.js),
// Win/Rewards/Special/JSON panels (panels.js), procedural generator, validation, save/load, and Playtest.

import { hitTest, renderCanvas } from "./canvas.js";
import { chipListHtml, renderInspector } from "./inspector.js";
import {
  activeZone,
  addZone,
  blankQuest,
  clearEscapeTo,
  clearHeroStarts,
  clearTeleport,
  deleteZone,
  ensureLayout,
  eraseAt,
  findEdgeEntityAt,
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
  setEscapeTo,
  setHeroStart,
  setStairs,
  setTeleportSquare,
  toggleBlocked,
  toggleEdge,
  zoneIds,
} from "./model.js";
import { openJsonModal, renderRewardsPanel, renderSpecialPanel, renderWinPanel } from "./panels.js";

const $ = id => document.getElementById(id);

let meta = {
  furniture: ["chest", "table", "bookcase", "tomb", "throne", "weapons_rack"],
  themes: ["dungeon", "cavern", "crypt", "outdoor"],
  styles: ["classic", "open", "cavern"],
  difficulties: ["easy", "normal", "hard"],
  winModes: ["boss", "clear"],
  noteKinds: ["treasure", "event", "rule", "monster", "trap", "secret", "search", "carry"],
  transitionKinds: ["stairs", "portal", "gate"],
  whenKinds: ["door", "revealed", "enter", "killed"],
  statueStates: ["asleep", "awake"],
  effects: ["scroll", "give", "addAlly", "placeMonster", "wake", "attack", "moveFurniture", "revealSecretDoor", "revealAll", "findEquipment", "mine"],
  monsters: { goblin: { name: "Goblin", abbr: "Go" }, orc: { name: "Orc", abbr: "Or" } },
  items: ["Potion of Healing", "Heroic Brew"],
  dreadSpells: ["Ball of Flame", "Escape", "Fear", "Firestorm"],
};

let quest = blankQuest();
let currentZoneId = "main";
let currentTool = "room";
let dragging = false;
let selected = null;

const toolState = {
  roomId: "R1",
  startSlot: 0,
  teleportNum: 2,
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
  $("qWandering").value = quest.wandering == null ? "__none__" : quest.wandering;
  renderWinPanel(quest, meta, () => redraw(false));
  renderRewardsPanel(quest, meta);
  renderSpecialPanel(quest, () => {
    renderWinPanel(quest, meta, () => redraw(false));
    if (selected && selected.kind === "letter") redraw(true);
  });
}

function syncNotesUI() {
  const z = activeZone(quest, currentZoneId);
  const box = $("notesList");
  const entries = Object.entries(z.notes || {});
  if (!entries.length) {
    box.innerHTML = `<div class="ed-dim">No notes in this zone. Use the Letter / Note tool to add one.</div>`;
    return;
  }
  box.innerHTML = entries.map(([L, n]) => {
    const extras = [n.kind, n.gold ? `${n.gold}g` : "", ...(n.items || []), n.when ? "event" : ""].filter(Boolean).join(", ");
    return `<div class="ed-note-row clickable" data-sel-note="${L}"><div><strong>${L}</strong> (${extras}): ${n.text || ""}</div>` +
      `<button type="button" data-del-note="${L}" title="Delete note">&times;</button></div>`;
  }).join("");
}

function renderToolOptions() {
  const box = $("toolOptions");
  const z = activeZone(quest, currentZoneId);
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
    const placed = (z.start || []).length;
    const slotOpts = [0, 1, 2, 3].map(i => {
      const p = (z.start || [])[i];
      return `<option value="${i}"${i === toolState.startSlot ? " selected" : ""}>Hero ${i + 1} (S${i + 1})${p ? ` (${p[0]},${p[1]})` : ""}</option>`;
    }).join("");
    box.innerHTML = `<label>Hero Slot <select id="optStartSlot">${slotOpts}</select></label>` +
      `<div class="ed-dim">${placed}/4 custom start squares set (auto-advances S1-S4).</div>` +
      `<button type="button" id="optClearStarts" class="wide">Use Stairs Instead (Clear)</button>`;
    $("optStartSlot").addEventListener("change", e => { toolState.startSlot = Number(e.target.value) || 0; });
    $("optClearStarts").addEventListener("click", () => { clearHeroStarts(z); toolState.startSlot = 0; renderToolOptions(); redraw(false); setMsg("Cleared custom hero starts."); });
  } else if (currentTool === "escapeTo") {
    box.innerHTML = `<div class="ed-dim">Click a square for the Escape Dread spell destination (Quest 8).</div>` +
      `<button type="button" id="optClearEsc" class="wide">Clear Escape Square</button>`;
    $("optClearEsc").addEventListener("click", () => { clearEscapeTo(z); redraw(false); setMsg("Cleared escapeTo."); });
  } else if (currentTool === "teleport") {
    const nums = Array.from({ length: 11 }, (_, i) => i + 2);
    const opts = nums.map(n => {
      const p = z.teleport && z.teleport[String(n)];
      return `<option value="${n}"${n === toolState.teleportNum ? " selected" : ""}>Roll ${n}${p ? ` (${p[0]},${p[1]})` : ""}</option>`;
    }).join("");
    box.innerHTML = `<label>Dice Total (2-12) <select id="optTpNum">${opts}</select></label>` +
      `<div class="ed-dim">${Object.keys(z.teleport || {}).length}/11 teleport squares set (auto-advances).</div>` +
      `<button type="button" id="optClearTp" class="wide">Clear Teleport Squares</button>`;
    $("optTpNum").addEventListener("change", e => { toolState.teleportNum = Number(e.target.value) || 2; });
    $("optClearTp").addEventListener("click", () => { clearTeleport(z); toolState.teleportNum = 2; renderToolOptions(); redraw(false); setMsg("Cleared teleport squares."); });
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
      `<div id="optNoteItems">${chipListHtml(toolState.noteItems, "data-rm-tool-item")}</div>` +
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
    box.innerHTML = `<div class="ed-dim">Click on the map to apply <strong>${currentTool}</strong> (click near a wall edge with Select to edit doors).</div>`;
  }
}

function redraw(refreshInspector = true) {
  const z = activeZone(quest, currentZoneId);
  renderCanvas($("edCanvas"), z, meta.monsters, selected);
  if (refreshInspector) {
    renderInspector(selected, z, quest, meta, {
      redraw,
      syncNotesUI,
      setMsg,
      clearSelected: () => { selected = null; },
      selectEntity: ent => { selected = ent; redraw(true); },
    });
  }
  syncNotesUI();
}

function syncAll() {
  syncZoneUI();
  syncMetaUI();
  renderToolOptions();
  redraw(true);
}

function applyToolAt(hit, isDrag) {
  const z = activeZone(quest, currentZoneId);
  if (hit.kind === "edge") {
    if (!isDrag) toggleEdge(z, currentTool, hit.d, hit.x, hit.y);
  } else {
    const { x, y } = hit;
    if (currentTool === "select") {
      if (!isDrag) {
        const edgeEnt = hit.nearEdge ? findEdgeEntityAt(z, hit.nearEdge.d, hit.nearEdge.x, hit.nearEdge.y) : null;
        selected = edgeEnt || findEntityAt(z, x, y);
        setMsg(selected ? `Selected ${selected.kind}.` : `Nothing placed at ${x},${y}.`);
      }
    } else if (currentTool === "room") setCellRoom(z, x, y, toolState.roomId);
    else if (currentTool === "corridor") setCellRoom(z, x, y, null);
    else if (currentTool === "void") setCellVoid(z, x, y, true);
    else if (currentTool === "rock") setCellRock(z, x, y, true);
    else if (currentTool === "erase") { setCellVoid(z, x, y, false); eraseAt(z, x, y); }
    else if (!isDrag) {
      if (currentTool === "stairs") setStairs(z, x, y);
      else if (currentTool === "start") { setHeroStart(z, toolState.startSlot, x, y); toolState.startSlot = (toolState.startSlot + 1) % 4; renderToolOptions(); }
      else if (currentTool === "escapeTo") setEscapeTo(z, x, y);
      else if (currentTool === "teleport") { setTeleportSquare(z, toolState.teleportNum, x, y); toolState.teleportNum = toolState.teleportNum >= 12 ? 2 : toolState.teleportNum + 1; renderToolOptions(); }
      else if (currentTool === "monster") placeMonster(z, x, y, toolState.monsterType, toolState.monsterName);
      else if (currentTool === "furniture") placeFurniture(z, x, y, toolState.furnType, toolState.furnW, toolState.furnH);
      else if (currentTool === "blocked") toggleBlocked(z, x, y);
      else if (currentTool === "trap") placeTrap(z, x, y, toolState.trapKind);
      else if (currentTool === "transition") placeTransition(z, x, y, toolState.trToZone, toolState.trToX, toolState.trToY, toolState.trKind, toolState.trLabel);
      else if (currentTool === "letter") placeLetterNote(z, x, y, toolState.letter, toolState.noteKind, toolState.noteGold, toolState.noteText, toolState.noteItems);
    }
  }
  redraw(true);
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
  const onResize = () => { resizeZone(activeZone(quest, currentZoneId), $("zoneW").value, $("zoneH").value); redraw(false); };
  $("zoneW").addEventListener("change", onResize);
  $("zoneH").addEventListener("change", onResize);
  $("zoneName").addEventListener("input", e => { if (isMultiZone(quest)) { activeZone(quest, currentZoneId).name = e.target.value; syncZoneUI(); } });
  $("zoneTheme").addEventListener("change", e => { ensureLayout(activeZone(quest, currentZoneId)).theme = e.target.value; });

  $("qId").addEventListener("change", e => { quest.id = Number(e.target.value) || 100; });
  $("qName").addEventListener("input", e => { quest.name = e.target.value; });
  $("qGoal").addEventListener("input", e => { quest.goal = e.target.value; });
  $("qParchment").addEventListener("input", e => { quest.parchment = e.target.value; });
  $("qWandering").addEventListener("change", e => { quest.wandering = e.target.value === "__none__" ? null : e.target.value; });

  $("notesList").addEventListener("click", e => {
    const delBtn = e.target.closest("button[data-del-note]");
    const z = activeZone(quest, currentZoneId);
    if (delBtn) {
      const L = delBtn.dataset.delNote;
      if (z.notes) delete z.notes[L];
      if (z.letters) delete z.letters[L];
      if (selected && selected.kind === "letter" && selected.letter === L) selected = null;
      redraw(true);
      return;
    }
    const row = e.target.closest("[data-sel-note]");
    if (row) {
      const L = row.dataset.selNote;
      const pos = (z.letters && z.letters[L]) || [0, 0];
      selected = { kind: "letter", letter: L, item: (z.notes || {})[L], x: pos[0], y: pos[1], w: 1, h: 1 };
      redraw(true);
      setMsg(`Selected note ${L}.`);
    }
  });

  $("btnNew").addEventListener("click", () => { quest = blankQuest(); currentZoneId = "main"; selected = null; syncAll(); setMsg("Created blank quest."); });
  $("btnValidate").addEventListener("click", () => { runValidate(); });
  $("btnJson").addEventListener("click", () => openJsonModal(quest, next => {
    quest = next;
    currentZoneId = zoneIds(quest)[0];
    selected = null;
    syncAll();
    runValidate();
    setMsg("Applied raw JSON.");
  }));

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
      selected = null;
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
  fillSelect($("qWandering"), [["__none__", "(None - use wanderingText)"], ...Object.entries(meta.monsters).map(([id, m]) => [id, m.name])], "goblin");

  wireEvents();
  syncAll();
  await refreshQuestList();
  await runValidate();
}

init();
