// editor/main.js: Visual Quest Editor entry point (Phase 4 of issue #24).
// Connects the SVG canvas, tool palette, zone manager, metadata form, procedural generator panel,
// live server validation, save/load/import/export, and Playtest button.

import { hitTest, renderCanvas } from "./canvas.js";
import {
  activeZone,
  addZone,
  blankQuest,
  deleteZone,
  ensureLayout,
  eraseAt,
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
};

let quest = blankQuest();
let currentZoneId = "main";
let currentTool = "room";
let dragging = false;

const toolState = {
  roomId: "R1",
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
  box.innerHTML = entries.map(([L, n]) =>
    `<div class="ed-note-row"><div><strong>${L}</strong> (${n.kind}${n.gold ? `, ${n.gold}g` : ""}): ${n.text || ""}</div>` +
    `<button type="button" data-del-note="${L}" title="Delete note">&times;</button></div>`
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
    box.innerHTML = `<div class="ed-grid2"><label>Letter <input type="text" id="optLetter" maxlength="2" value="${toolState.letter}"></label>` +
      `<label>Kind <select id="optNoteKind">${noteOpts}</select></label></div>` +
      `<label>Gold <input type="number" id="optNoteGold" min="0" value="${toolState.noteGold}"></label>` +
      `<label>Text <textarea id="optNoteText" rows="2">${toolState.noteText}</textarea></label>`;
    $("optLetter").addEventListener("input", e => { toolState.letter = e.target.value.toUpperCase(); });
    $("optNoteKind").addEventListener("change", e => { toolState.noteKind = e.target.value; });
    $("optNoteGold").addEventListener("change", e => { toolState.noteGold = Number(e.target.value) || 0; });
    $("optNoteText").addEventListener("input", e => { toolState.noteText = e.target.value; });
  } else {
    box.innerHTML = `<div style="color:var(--ink-dim);font-size:11px">Click or drag on the map to apply <strong>${currentTool}</strong>.</div>`;
  }
}

function redraw() {
  const z = activeZone(quest, currentZoneId);
  renderCanvas($("edCanvas"), z, meta.monsters);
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
    if (currentTool === "room") setCellRoom(z, x, y, toolState.roomId);
    else if (currentTool === "corridor") setCellRoom(z, x, y, null);
    else if (currentTool === "void") setCellVoid(z, x, y, true);
    else if (currentTool === "rock") setCellRock(z, x, y, true);
    else if (currentTool === "erase") { setCellVoid(z, x, y, false); eraseAt(z, x, y); }
    else if (!isDrag) {
      if (currentTool === "stairs") setStairs(z, x, y);
      else if (currentTool === "monster") placeMonster(z, x, y, toolState.monsterType, toolState.monsterName);
      else if (currentTool === "furniture") placeFurniture(z, x, y, toolState.furnType, toolState.furnW, toolState.furnH);
      else if (currentTool === "blocked") toggleBlocked(z, x, y);
      else if (currentTool === "trap") placeTrap(z, x, y, toolState.trapKind);
      else if (currentTool === "transition") placeTransition(z, x, y, toolState.trToZone, toolState.trToX, toolState.trToY, toolState.trKind, toolState.trLabel);
      else if (currentTool === "letter") placeLetterNote(z, x, y, toolState.letter, toolState.noteKind, toolState.noteGold, toolState.noteText);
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

  $("zoneSelect").addEventListener("change", e => { currentZoneId = e.target.value; syncAll(); });
  $("btnAddZone").addEventListener("click", () => { currentZoneId = addZone(quest); syncAll(); setMsg(`Added ${currentZoneId}.`); });
  $("btnDelZone").addEventListener("click", () => {
    const next = deleteZone(quest, currentZoneId);
    if (next) { currentZoneId = next; syncAll(); setMsg("Zone removed."); }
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

  $("btnNew").addEventListener("click", () => { quest = blankQuest(); currentZoneId = "main"; syncAll(); setMsg("Created blank quest."); });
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
    if (res.ok) meta = await res.json();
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
