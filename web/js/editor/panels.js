// editor/panels.js: Right-sidebar panels for Win Conditions, Rewards & Bounties, Special Quest Rules,
// and the Raw JSON Modal (issue #25). Owns rendering and mutating quest-level rules fields.

import { allQuestAllies, allQuestMonsters } from "./model.js";

const $ = id => document.getElementById(id);

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" })[c]);
}

function winList(quest) {
  if (quest.win == null) return [];
  return Array.isArray(quest.win) ? quest.win : [quest.win];
}

function saveWinList(quest, list) {
  if (!list.length) delete quest.win;
  else if (list.length === 1) quest.win = list[0];
  else quest.win = list;
}

function renderWinPanel(quest, meta, onChange) {
  const box = $("winPanel");
  const list = winList(quest);
  const monIds = allQuestMonsters(quest).map(m => m.id);
  const allyIds = allQuestAllies(quest);
  const items = [...(meta.items || []), ...Object.keys(quest.questItems || {})];

  const rows = list.map((c, i) => {
    const kind = c.escaped ? "escaped"
      : c.allyHome ? "allyHome"
      : c.carrying ? "carrying"
      : c.carried ? "carried"
      : c.killed === "all" ? "killed_all"
      : Array.isArray(c.killed) ? "killed_ids"
      : "stairs";
    const home = c.home !== false;
    let extra = "";
    if (kind === "killed_ids") {
      extra = `<label>Monster IDs (comma sep: ${esc(monIds.slice(0, 6).join(", "))})<input type="text" data-w-ids="${i}" value="${esc((c.killed || []).join(", "))}"></label>`;
    } else if (kind === "carried") {
      const opts = items.map(it => `<option value="${esc(it)}"${it === c.carried ? " selected" : ""}>${esc(it)}</option>`).join("");
      extra = `<label>Carried Item <select data-w-carried="${i}">${opts}</select></label>`;
    } else if (kind === "carrying") {
      extra = `<div class="ed-grid2"><label>Item <input type="text" data-w-citem="${i}" value="${esc((c.carrying && c.carrying.item) || "Royal Chest")}"></label>` +
        `<label>Count <input type="number" min="1" data-w-ccnt="${i}" value="${(c.carrying && c.carrying.count) || 1}"></label></div>`;
    } else if (kind === "allyHome") {
      extra = `<label>Ally ID (${esc(allyIds.join(", ") || "e.g. ragnar")})<input type="text" data-w-ally="${i}" value="${esc(c.allyHome || "")}"></label>`;
    }
    return `<div class="ed-sub">` +
      `<div class="ed-row"><select data-w-kind="${i}">` +
      `<option value="stairs"${kind === "stairs" ? " selected" : ""}>Reach Stairs (home)</option>` +
      `<option value="escaped"${kind === "escaped" ? " selected" : ""}>All Survivors Escape</option>` +
      `<option value="killed_all"${kind === "killed_all" ? " selected" : ""}>Kill All Monsters</option>` +
      `<option value="killed_ids"${kind === "killed_ids" ? " selected" : ""}>Kill Specific Monster(s)</option>` +
      `<option value="carried"${kind === "carried" ? " selected" : ""}>Carry Item</option>` +
      `<option value="carrying"${kind === "carrying" ? " selected" : ""}>Carry N Chests/Items</option>` +
      `<option value="allyHome"${kind === "allyHome" ? " selected" : ""}>Escort Ally Home</option>` +
      `</select><button type="button" data-w-del="${i}" title="Remove condition">&times;</button></div>` +
      extra +
      (kind !== "escaped" ? `<label class="ed-chk"><input type="checkbox" data-w-home="${i}"${home ? " checked" : ""}> Must return to stairs</label>` : "") +
      `</div>`;
  }).join("");

  box.innerHTML = (rows || `<div class="ed-dim">No automatic win condition (GM decides).</div>`) +
    `<button type="button" id="btnAddWin" class="wide">+ Add Win Condition</button>`;

  $("btnAddWin").addEventListener("click", () => {
    const next = [...list, { killed: "all", home: false }];
    saveWinList(quest, next);
    renderWinPanel(quest, meta, onChange);
    onChange();
  });

  box.querySelectorAll("[data-w-del]").forEach(el => el.addEventListener("click", () => {
    const next = list.filter((_, idx) => idx !== Number(el.dataset.wDel));
    saveWinList(quest, next);
    renderWinPanel(quest, meta, onChange);
    onChange();
  }));

  box.querySelectorAll("[data-w-kind]").forEach(el => el.addEventListener("change", () => {
    const i = Number(el.dataset.wKind), k = el.value;
    const next = [...list];
    if (k === "stairs") next[i] = {};
    else if (k === "escaped") next[i] = { escaped: true };
    else if (k === "killed_all") next[i] = { killed: "all", home: false };
    else if (k === "killed_ids") next[i] = { killed: monIds.length ? [monIds[0]] : ["m1"], home: true };
    else if (k === "carried") next[i] = { carried: items[0] || "Potion of Healing", home: true };
    else if (k === "carrying") next[i] = { carrying: { item: "Royal Chest", count: 1 }, home: true };
    else if (k === "allyHome") next[i] = { allyHome: allyIds[0] || "ragnar", home: true };
    saveWinList(quest, next);
    renderWinPanel(quest, meta, onChange);
    onChange();
  }));

  box.querySelectorAll("[data-w-home]").forEach(el => el.addEventListener("change", () => {
    const i = Number(el.dataset.wHome);
    list[i].home = el.checked;
    saveWinList(quest, list);
    onChange();
  }));
  box.querySelectorAll("[data-w-ids]").forEach(el => el.addEventListener("input", () => {
    const i = Number(el.dataset.wIds);
    list[i].killed = el.value.split(",").map(s => s.trim()).filter(Boolean);
    saveWinList(quest, list);
  }));
  box.querySelectorAll("[data-w-carried]").forEach(el => el.addEventListener("change", () => {
    list[Number(el.dataset.wCarried)].carried = el.value;
    saveWinList(quest, list);
  }));
  box.querySelectorAll("[data-w-citem]").forEach(el => el.addEventListener("input", () => {
    list[Number(el.dataset.wCitem)].carrying.item = el.value;
    saveWinList(quest, list);
  }));
  box.querySelectorAll("[data-w-ccnt]").forEach(el => el.addEventListener("change", () => {
    list[Number(el.dataset.wCcnt)].carrying.count = Math.max(1, Number(el.value) || 1);
    saveWinList(quest, list);
  }));
  box.querySelectorAll("[data-w-ally]").forEach(el => el.addEventListener("input", () => {
    list[Number(el.dataset.wAlly)].allyHome = el.value.trim();
    saveWinList(quest, list);
  }));
}

function renderRewardsPanel(quest, meta) {
  const box = $("rewardsPanel");
  const list = quest.reward == null ? [] : (Array.isArray(quest.reward) ? quest.reward : [quest.reward]);
  const saveList = next => {
    if (!next.length) delete quest.reward;
    else if (next.length === 1) quest.reward = next[0];
    else quest.reward = next;
  };

  const rewRows = list.map((r, i) =>
    `<div class="ed-sub">` +
    `<div class="ed-grid2">` +
    `<label>Gold <input type="number" min="0" step="25" data-r-gold="${i}" value="${r.gold || 0}"></label>` +
    `<label>Title <input type="text" data-r-title="${i}" value="${esc(r.title || "")}" placeholder="Optional"></label>` +
    `</div>` +
    `<div class="ed-row">` +
    `<label class="ed-chk" style="flex:1"><input type="checkbox" data-r-split="${i}"${r.split ? " checked" : ""}> Split gold</label>` +
    `<button type="button" data-r-del="${i}">&times;</button>` +
    `</div></div>`
  ).join("");

  const bounty = quest.bounty || {};
  const monOpts = Object.entries(meta.monsters || {}).map(([id, m]) => `<option value="${esc(id)}">${esc(m.name)}</option>`).join("");
  const bRows = Object.entries(bounty).map(([t, g]) =>
    `<div class="ed-note-row"><span>${esc(t)}: ${g}g</span><button type="button" data-b-del="${esc(t)}">&times;</button></div>`
  ).join("");

  box.innerHTML = (rewRows || `<div class="ed-dim">No quest rewards.</div>`) +
    `<button type="button" id="btnAddReward" class="wide">+ Add Reward</button>` +
    `<label style="margin-top:6px">Monster Bounties<div class="ed-row"><select id="bMonSel">${monOpts}</select><input type="number" id="bGold" min="5" step="5" value="20" style="width:62px"><button type="button" id="bAdd">+</button></div></label>` +
    `<div id="bList">${bRows || `<div class="ed-dim">No bounties.</div>`}</div>`;

  $("btnAddReward").addEventListener("click", () => {
    saveList([...list, { gold: 100, split: true }]);
    renderRewardsPanel(quest, meta);
  });
  box.querySelectorAll("[data-r-del]").forEach(el => el.addEventListener("click", () => {
    saveList(list.filter((_, idx) => idx !== Number(el.dataset.rDel)));
    renderRewardsPanel(quest, meta);
  }));
  box.querySelectorAll("[data-r-gold]").forEach(el => el.addEventListener("change", () => {
    const g = Number(el.value) || 0, r = list[Number(el.dataset.rGold)];
    if (g > 0) r.gold = g; else delete r.gold;
    saveList(list);
  }));
  box.querySelectorAll("[data-r-title]").forEach(el => el.addEventListener("input", () => {
    const v = el.value.trim(), r = list[Number(el.dataset.rTitle)];
    if (v) r.title = v; else delete r.title;
    saveList(list);
  }));
  box.querySelectorAll("[data-r-split]").forEach(el => el.addEventListener("change", () => {
    const r = list[Number(el.dataset.rSplit)];
    if (el.checked) r.split = true; else delete r.split;
    saveList(list);
  }));
  $("bAdd").addEventListener("click", () => {
    const t = $("bMonSel").value, g = Math.max(1, Number($("bGold").value) || 10);
    if (!quest.bounty) quest.bounty = {};
    quest.bounty[t] = g;
    renderRewardsPanel(quest, meta);
  });
  box.querySelectorAll("[data-b-del]").forEach(el => el.addEventListener("click", () => {
    if (!quest.bounty) return;
    delete quest.bounty[el.dataset.bDel];
    if (!Object.keys(quest.bounty).length) delete quest.bounty;
    renderRewardsPanel(quest, meta);
  }));
}

function renderSpecialPanel(quest, onSyncMeta) {
  const box = $("specialPanel");
  const qi = quest.questItems || {};
  const qiRows = Object.keys(qi).map(name =>
    `<div class="ed-note-row"><span>${esc(name)}</span><button type="button" data-qi-del="${esc(name)}">&times;</button></div>`
  ).join("");

  box.innerHTML = `<label class="ed-chk"><input type="checkbox" id="spEscape"${quest.escape ? " checked" : ""}> Escape Quest (heroes leave on stairs)</label>` +
    `<label class="ed-chk"><input type="checkbox" id="spEquipTaken"${quest.equipmentTaken ? " checked" : ""}> Equipment Taken at Start (Quest 6)</label>` +
    `<label class="ed-chk"><input type="checkbox" id="spFallHurt"${quest.fallingBlocks === "hurt" ? " checked" : ""}> Loose Ceiling / Falling Blocks Hurt (Quest 13)</label>` +
    `<label>Wandering Text (when Wandering = None)<input type="text" id="spWandText" value="${esc(quest.wanderingText || "")}" placeholder="Optional"></label>` +
    `<label>Custom Quest Items<div class="ed-row"><input type="text" id="qiName" placeholder="e.g. Star of the West"><button type="button" id="qiAdd">+</button></div></label>` +
    `<div id="qiList">${qiRows || `<div class="ed-dim">No custom quest items.</div>`}</div>`;

  $("spEscape").addEventListener("change", e => { if (e.target.checked) quest.escape = true; else delete quest.escape; });
  $("spEquipTaken").addEventListener("change", e => { if (e.target.checked) quest.equipmentTaken = true; else delete quest.equipmentTaken; });
  $("spFallHurt").addEventListener("change", e => { if (e.target.checked) quest.fallingBlocks = "hurt"; else delete quest.fallingBlocks; });
  $("spWandText").addEventListener("input", e => { const v = e.target.value.trim(); if (v) quest.wanderingText = v; else delete quest.wanderingText; });
  $("qiAdd").addEventListener("click", () => {
    const name = $("qiName").value.trim();
    if (!name) return;
    if (!quest.questItems) quest.questItems = {};
    quest.questItems[name] = {};
    renderSpecialPanel(quest, onSyncMeta);
    onSyncMeta();
  });
  box.querySelectorAll("[data-qi-del]").forEach(el => el.addEventListener("click", () => {
    if (!quest.questItems) return;
    delete quest.questItems[el.dataset.qiDel];
    if (!Object.keys(quest.questItems).length) delete quest.questItems;
    renderSpecialPanel(quest, onSyncMeta);
    onSyncMeta();
  }));
}

function openJsonModal(quest, onApply) {
  const modal = $("jsonModal"), ta = $("jsonText"), err = $("jsonErr");
  ta.value = JSON.stringify(quest, null, 2);
  err.textContent = "";
  modal.hidden = false;
  $("btnJsonApply").onclick = () => {
    try {
      const parsed = JSON.parse(ta.value);
      modal.hidden = true;
      onApply(parsed);
    } catch (e) {
      err.textContent = "Invalid JSON: " + e.message;
    }
  };
  $("btnJsonClose").onclick = () => { modal.hidden = true; };
}

export { openJsonModal, renderRewardsPanel, renderSpecialPanel, renderWinPanel };
