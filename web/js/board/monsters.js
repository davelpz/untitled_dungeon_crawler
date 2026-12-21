// board/monsters.js: Right-side monster rail (grouped by type, named bosses separate) and click-to-inspect modal.
import { $, esc, fxChips, hpOf, maxHpOf, MON_META, requestRender, S, shownMonsters, ui } from "./core.js";
import { statHtml } from "./hud.js";

let openMonsterKey = null;
let lastMonsterHtml = "";

function monsterSlug(name) {
  return String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
}

// Group revealed monsters: named bosses get their own card; regular monsters group by type (`m.t`).
function monsterGroups() {
  const list = Object.values(shownMonsters());
  const byKey = new Map();
  for (const m of list) {
    const isBoss = !!m.name;
    const key = isBoss ? `boss:${m.id}` : `type:${m.t}`;
    let g = byKey.get(key);
    if (!g) {
      const meta = MON_META[m.t] || [m.t, "?"];
      g = {
        key,
        isBoss,
        type: m.t,
        label: m.name || meta[0],
        typeLabel: meta[0],
        abbr: meta[1],
        rep: m,
        members: [],
      };
      byKey.set(key, g);
    }
    g.members.push(m);
  }
  const groups = [...byKey.values()];
  for (const g of groups) {
    g.members.sort((a, b) => String(a.id).localeCompare(String(b.id)));
  }
  // Named bosses first, then toughest monster types first.
  groups.sort((a, b) => {
    if (a.isBoss !== b.isBoss) return a.isBoss ? -1 : 1;
    const hpDiff = maxHpOf(b.rep) - maxHpOf(a.rep);
    if (hpDiff) return hpDiff;
    return a.label.localeCompare(b.label);
  });
  return groups;
}

function portraitHtml(g) {
  const bossSlug = g.isBoss ? monsterSlug(g.label) : "";
  const typeSlug = g.type;
  const src = bossSlug ? `portraits/${bossSlug}.webp` : `portraits/${typeSlug}.webp`;
  const fallback = bossSlug ? `portraits/${typeSlug}.webp` : "";
  // On error: boss falls back to its base type portrait, then to the abbreviation badge.
  return `<img alt="" src="${esc(src)}" data-fb="${esc(fallback)}" data-abbr="${esc(g.abbr)}">`;
}

function wirePortraitFallbacks(root) {
  root.querySelectorAll("img[data-abbr]").forEach(img => {
    img.addEventListener("error", () => {
      const fb = img.dataset.fb;
      if (fb) {
        img.dataset.fb = "";
        img.src = fb;
      } else {
        const span = document.createElement("span");
        span.className = "init";
        span.textContent = img.dataset.abbr || "?";
        img.replaceWith(span);
      }
    });
  });
}

function hpSummary(g) {
  const hps = g.members.map(hpOf);
  if (g.members.length === 1) return `${hps[0]}`;
  const lo = Math.min(...hps), hi = Math.max(...hps);
  return lo === hi ? `${hi}` : `${lo}-${hi}`;
}

function renderMonsters() {
  const wrap = $("hudMonsters"), box = $("monsters");
  if (!wrap || !box) return;
  const groups = monsterGroups();
  wrap.hidden = groups.length === 0;
  if (!groups.length) {
    box.innerHTML = "";
    if (openMonsterKey) closeMonster();
    return;
  }
  box.innerHTML = groups.map(g => {
    const m = g.rep;
    const maxHp = maxHpOf(m);
    const acc = m.accuracy ?? 0;
    const pwr = m.power ?? m.attack ?? 1;
    const eva = m.evasion ?? 10;
    const arm = typeof m.armor === "number" ? m.armor : 0;
    const mv = m.movement ?? m.move ?? 6;
    const hpText = hpSummary(g);
    const anySelected = g.members.some(x => x.id === ui.selected);
    const anyHurt = g.members.some(x => hpOf(x) < maxHpOf(x));
    const badge = g.isBoss
      ? `<span class="m-badge boss">BOSS</span>`
      : (g.members.length > 1 ? `<span class="m-badge">&times;${g.members.length}</span>` : "");
    return `<button type="button" class="mcard${g.isBoss ? " boss" : ""}${anySelected ? " selected" : ""}${anyHurt ? " hurt" : ""}" data-mkey="${esc(g.key)}" aria-label="${esc(g.label)} stats">
      <div class="pt">${portraitHtml(g)}${badge}</div>
      <div class="stats">${statHtml("body", hpText, `HP ${hpText}/${maxHp}`)}${statHtml("atk", `${pwr}d6`, `Power ${pwr}d6 · Accuracy +${acc}`)}${statHtml("def", eva, `Evasion ${eva} · Armor ${arm}`)}${statHtml("mind", arm, `Armor ${arm} · Move ${mv}`)}</div>
      <div class="nm">${esc(g.label)}</div>
      <div class="top">
        <span class="name">${esc(g.label)}${g.members.length > 1 ? ` <small class="mcount">&times;${g.members.length}</small>` : ""}${g.isBoss ? ` <small class="mboss">Boss</small>` : ""}</span>
        <span class="gauges"><span class="gauge" title="HP">HP ${hpText}/${maxHp}</span><span class="gauge" title="Move">${mv}m</span></span>
      </div>
      <div class="bottom">
        <span><span class="lbl">Acc</span> <strong>+${acc}</strong><span class="sep">&middot;</span><span class="lbl">Pwr</span> <strong>${pwr}d6</strong><span class="sep">&middot;</span><span class="lbl">Eva</span> <strong>${eva}</strong><span class="sep">&middot;</span><span class="lbl">Arm</span> <strong>${arm}</strong></span>
        <span class="more">Info &rsaquo;</span>
      </div>
    </button>`;
  }).join("");
  wirePortraitFallbacks(box);
  box.querySelectorAll("[data-mkey]").forEach(b => b.addEventListener("click", () => openMonster(b.dataset.mkey)));
  if (openMonsterKey) openMonster(openMonsterKey);
}

const COUNT_WORDS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];
function countPhrase(n, isBoss) {
  if (isBoss) return "Named Boss";
  const w = COUNT_WORDS[n] || String(n);
  return `${w} on the board`;
}

function openMonster(key) {
  const g = monsterGroups().find(x => x.key === key);
  if (!g) { closeMonster(); return; }
  openMonsterKey = key;
  const m = g.rep;
  const maxHp = maxHpOf(m);
  const acc = m.accuracy ?? 0;
  const pwr = m.power ?? m.attack ?? 1;
  const eva = m.evasion ?? 10;
  const arm = typeof m.armor === "number" ? m.armor : 0;
  const mv = m.movement ?? m.move ?? 6;
  const statBox = (iconCls, val, label, title) =>
    `<div class="m-statbox" title="${esc(title)}">${statHtml(iconCls, val, title)}<span class="m-statlbl">${esc(label)}</span></div>`;

  const traits = [];
  if (m.statue) traits.push("Sleeping statue (cannot act or be harmed until awakened)");
  if (m.harmedOnlyBy) traits.push(`Harmed only by: ${m.harmedOnlyBy}`);
  if (Array.isArray(m.immune) && m.immune.length) traits.push(`Immune to: ${m.immune.join(", ")}`);
  if (m.spells && Object.keys(m.spells).length) {
    const sp = Object.entries(m.spells).map(([n, c]) => (c > 1 ? `${n} (${c})` : n)).join(", ");
    traits.push(`Dread Spells: ${sp}`);
  }
  const traitsHtml = traits.length
    ? `<ul class="m-traits">${traits.map(t => `<li>${esc(t)}</li>`).join("")}</ul>`
    : "";

  const membersHtml = g.members.map((x, i) => {
    const xhp = hpOf(x), xmax = maxHpOf(x);
    const label = g.members.length > 1 ? `${g.label} ${i + 1}` : g.label;
    const isSel = ui.selected === x.id;
    const status = [];
    if (x.actionsPenalty) status.push(`Staggered (-${x.actionsPenalty} Action${x.actionsPenalty === 1 ? "" : "s"})`);
    if (x.movePenalty) status.push(`Chilled (-${x.movePenalty} Move)`);
    if ((S && x.skipRound === S.round) || (x.actionsPenalty || 0) >= 2) status.push("Skips next turn");
    const statusTxt = status.length ? `<span class="m-status">${esc(status.join(" · "))}</span>` : "";
    return `<div class="m-row${isSel ? " selected" : ""}">
      <div class="m-row-main">
        <strong>${esc(label)}</strong>
        ${statusTxt}
        ${fxChips(x)}
      </div>
      <div class="m-row-right">
        <span class="m-hp"><span class="m-heart" aria-hidden="true">&#9829;</span> ${xhp} of ${xmax}</span>
        <button type="button" class="m-selbtn${isSel ? " on" : ""}" data-select-monster="${esc(x.id)}">${isSel ? "Selected" : "Select"}</button>
      </div>
    </div>`;
  }).join("");

  const html = `
    <div class="m-dialog">
      <div class="m-dialog-pt">${portraitHtml(g)}</div>
      <div class="m-dialog-body">
        <div class="m-dialog-head">
          <div>
            <h2 id="monsterModalTitle">${esc(g.label)}${g.isBoss ? ` <small class="htype">${esc(g.typeLabel)}</small>` : ""}</h2>
            <div class="m-dialog-sub">${esc(countPhrase(g.members.length, g.isBoss))}</div>
          </div>
          <button type="button" class="m-close" data-mact="close" aria-label="Close">&times;</button>
        </div>
        <div class="m-statrow">
          ${statBox("atk", `${pwr}d6`, "Power", `Power ${pwr}d6 · Accuracy +${acc}`)}
          ${statBox("atk", `+${acc}`, "Acc", `Accuracy +${acc}`)}
          ${statBox("def", eva, "Evasion", `Evasion ${eva}`)}
          ${statBox("mind", arm, "Armor", `Armor ${arm}`)}
          ${statBox("body", maxHp, "HP", `Max HP ${maxHp}`)}
          <div class="m-statbox" title="Movement ${mv} squares"><span class="stat mv"><span class="mv-v">${mv}</span></span><span class="m-statlbl">Move</span></div>
        </div>
        ${traitsHtml}
        <div class="m-list">${membersHtml}</div>
      </div>
    </div>`;

  if (html !== lastMonsterHtml || $("monsterModal").hidden) {
    $("monsterModalBody").innerHTML = html;
    wirePortraitFallbacks($("monsterModalBody"));
    lastMonsterHtml = html;
  }
  $("monsterModal").hidden = false;
}

function closeMonster() {
  openMonsterKey = null;
  lastMonsterHtml = "";
  const el = $("monsterModal");
  if (el) el.hidden = true;
}

$("monsterModalBody").addEventListener("click", e => {
  const closeBtn = e.target.closest("[data-mact='close']");
  if (closeBtn) { closeMonster(); return; }
  const selBtn = e.target.closest("[data-select-monster]");
  if (selBtn) {
    ui.selected = selBtn.dataset.selectMonster;
    closeMonster();
    requestRender();
  }
});
$("monsterModal").addEventListener("click", e => { if (e.target.id === "monsterModal") closeMonster(); });

export { closeMonster, openMonster, openMonsterKey, renderMonsters };
