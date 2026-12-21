// board/newcampaign.js: The New campaign screens on the title screen (issue #68): pick the quest book, build the
// party (1 to 4 different heroes from the sets turned on, in turn order), name the campaign and start it.
//
// What it owns: the three steps and the choices on them. What may be offered comes from the server
// (GET /api/campaigns/new: hqgm.rules.campaign.new_campaign_options), so this screen never knows a rule of its own
// beyond "pick within those limits"; POST /api/campaigns checks the choice again (party_refusal) and its refusal is
// shown as it comes. What it does not own: the title screen around it (board/title.js), switching to the new
// campaign (the server does it, and every board reloads: main.js). Each chosen hero may be given a name (issue
// #98) in the turn order list; the server checks names too (rules.campaign.names_refusal) and says why it refuses.
import { $, esc, HERO_META, ui } from "./core.js";
import { figureStats } from "../shared.js";

const STEPS = ["book", "party", "confirm"];
let opts = null;           // the server's options
let step = "book";
let choice = null;         // {questBook, heroSets: [...], party: [...], name, names: {hero id: name}}
let say = () => {};        // writes a line under the panel (title.js's message line)
let started = () => {};    // called just before the campaign is asked for (title.js: back into the game after it)

async function openNewCampaign(hooks) {
  say = hooks.say; started = hooks.started;
  step = "book";
  $("ncBody").innerHTML = `<p class="ts-none">Loading…</p>`;
  try {
    const r = await fetch("/api/campaigns/new", { cache: "no-store" });
    opts = r.ok ? await r.json() : null;
  } catch (e) { opts = null; }
  if (!opts || !opts.ok) { $("ncBody").innerHTML = `<p class="ts-none">The server cannot start campaigns here.</p>`; return; }
  choice = { ...opts.default, heroSets: [...opts.default.heroSets], party: [...opts.default.party], name: "", names: {} };
  draw();
}

// ---------- drawing ----------
function heroInfo(id) {
  for (const s of opts.heroSets) { const h = s.heroes.find(x => x.id === id); if (h) return h; }
  return { id, label: id };
}
function portrait(id) {
  const m = HERO_META[id] || { init: (id[0] || "?").toUpperCase(), color: "#555" };
  const pic = ui.portraits[id] ? `<img alt="" src="${ui.portraits[id]}">` : `<span class="init">${esc(m.init)}</span>`;
  return `<span class="ts-pt big" style="--c:${esc(m.color)}">${pic}</span>`;
}
function draw() {
  for (const li of document.querySelectorAll("#tsNewPanel .nc-steps li")) {
    const i = STEPS.indexOf(li.dataset.step), now = STEPS.indexOf(step);
    li.classList.toggle("on", i === now); li.classList.toggle("done", i < now);
  }
  $("ncBody").innerHTML = step === "book" ? drawBook() : step === "party" ? drawParty() : drawConfirm();
  const last = step === "confirm";
  $("ncNext").textContent = last ? "Start Quest 1" : "Next";
  $("ncNext").disabled = !ready();
  $("ncBack").textContent = step === "book" ? "Cancel" : "Back";
  if (last) { const n = $("ncName"); n.value = choice.name; n.focus(); }
}
function ready() {
  if (step === "party") return choice.party.length >= opts.party.min && choice.party.length <= opts.party.max;
  return !!choice.questBook;
}
function drawBook() {
  return `<p class="nc-q">Which quest book will you play?</p><div class="nc-books">` + opts.books.map(b =>
    `<button type="button" class="nc-book" data-book="${esc(b.id)}" aria-pressed="${b.id === choice.questBook}">
      <span class="nc-bt">${esc(b.title)}</span><small>${b.quests} quest${b.quests === 1 ? "" : "s"} ready</small></button>`).join("") + `</div>`;
}
function drawParty() {
  const max = opts.party.max, full = choice.party.length >= max;
  const setRow = opts.heroSets.length > 1 ? `<div class="nc-sets">Heroes from ` + opts.heroSets.map(s => {
    const on = choice.heroSets.includes(s.id), only = on && choice.heroSets.length === 1;
    return `<label class="chk"><input type="checkbox" data-set="${esc(s.id)}"${on ? " checked" : ""}${only ? " disabled" : ""}> ${esc(s.title)}</label>`;
  }).join("") + `</div>` : "";
  const offered = opts.heroSets.filter(s => choice.heroSets.includes(s.id)).flatMap(s => s.heroes);
  const cards = offered.map(h => {
    const at = choice.party.indexOf(h.id), picked = at >= 0, st = figureStats(h);
    return `<button type="button" class="nc-hero" data-hero="${esc(h.id)}" aria-pressed="${picked}"${!picked && full ? " disabled" : ""}>
      ${picked ? `<span class="nc-n">${at + 1}</span>` : ""}${portrait(h.id)}
      <span class="nc-hn">${esc(h.label)}</span><small class="nc-role">${esc(h.role || "")}</small>
      <span class="nc-stats"><span>HP <b>${st.hp}</b></span><span>Move <b>${st.movement}</b></span><span>Acc <b>+${st.accuracy}</b></span><span>Pwr <b>${st.power}d6</b></span><span>Eva <b>${st.evasion}</b></span><span>Arm <b>${st.armor}</b></span></span>
    </button>`;
  }).join("");
  const order = choice.party.map((id, i) => `<li><span class="nc-n">${i + 1}</span><span class="nc-ot">${esc(heroInfo(id).label)}</span>
      <input class="nc-hname" data-hname="${esc(id)}" maxlength="${opts.nameMax || 20}" placeholder="Name (optional)" autocomplete="off"
        value="${esc(choice.names[id] || "")}" aria-label="A name for the ${esc(heroInfo(id).label)} (optional)">
      <span class="nc-mv"><button type="button" data-up="${i}" title="Earlier in the turn order"${i === 0 ? " disabled" : ""}>&#x2191;</button><button type="button" data-down="${i}" title="Later in the turn order"${i === choice.party.length - 1 ? " disabled" : ""}>&#x2193;</button><button type="button" data-drop="${i}" title="Leave this hero out">&#x2715;</button></span></li>`).join("");
  return `<p class="nc-q">Choose ${opts.party.min} to ${max} heroes: ${choice.party.length} chosen. Heroes take their turns in this order; give them names if you like.</p>
    ${setRow}<div class="nc-heroes">${cards}</div>
    <ol class="nc-order">${order || `<li class="nc-empty">No heroes chosen yet.</li>`}</ol>`;
}
function drawConfirm() {
  const book = opts.books.find(b => b.id === choice.questBook);
  return `<label class="nc-namel">Campaign name <input id="ncName" maxlength="60" placeholder="New campaign" autocomplete="off"></label>
    <div class="nc-sum"><div><span class="dim">Quest book</span> ${esc(book ? book.title : choice.questBook)}</div>
      <div><span class="dim">Party, in turn order</span> ${choice.party.map(id => esc(named(id))).join(", ")}</div></div>
    <p class="ts-note">Quest 1 is set up on Start, ready for your party to face Malakor.</p>`;
}

// "Borin (Dwarf)", or "Dwarf" without a name.
function named(id) {
  const n = (choice.names[id] || "").trim(), t = heroInfo(id).label;
  return n ? `${n} (${t})` : t;
}

// ---------- choosing ----------
$("ncBody").addEventListener("click", e => {
  const t = e.target.closest("button"); if (!t || t.disabled) return;
  if (t.dataset.book) choice.questBook = t.dataset.book;
  else if (t.dataset.hero) {
    const id = t.dataset.hero, at = choice.party.indexOf(id);
    if (at >= 0) choice.party.splice(at, 1); else if (choice.party.length < opts.party.max) choice.party.push(id);
  } else if (t.dataset.up !== undefined) move(+t.dataset.up, -1);
  else if (t.dataset.down !== undefined) move(+t.dataset.down, 1);
  else if (t.dataset.drop !== undefined) choice.party.splice(+t.dataset.drop, 1);
  else return;
  draw();
});
$("ncBody").addEventListener("change", e => {
  const s = e.target.dataset && e.target.dataset.set; if (!s) return;
  if (e.target.checked) { if (!choice.heroSets.includes(s)) choice.heroSets.push(s); }
  else {
    choice.heroSets = choice.heroSets.filter(x => x !== s);
    const gone = new Set((opts.heroSets.find(x => x.id === s) || { heroes: [] }).heroes.map(h => h.id));
    choice.party = choice.party.filter(h => !gone.has(h));       // heroes of a set turned off leave the party
  }
  draw();
});
$("ncBody").addEventListener("input", e => {
  if (e.target.id === "ncName") choice.name = e.target.value;
  else if (e.target.dataset.hname) choice.names[e.target.dataset.hname] = e.target.value;   // kept, no redraw (focus)
});
$("ncBody").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id === "ncName") { e.preventDefault(); next(); } });
function move(i, by) {
  const j = i + by; if (j < 0 || j >= choice.party.length) return;
  [choice.party[i], choice.party[j]] = [choice.party[j], choice.party[i]];
}
function back() {
  const i = STEPS.indexOf(step);
  if (i === 0) return false;                           // title.js goes back to the menu
  step = STEPS[i - 1]; say(""); draw(); return true;
}
async function next() {
  if (!ready()) return;
  const i = STEPS.indexOf(step);
  if (i < STEPS.length - 1) { step = STEPS[i + 1]; draw(); return; }
  started(true);
  say("Setting up Quest 1…");
  $("ncNext").disabled = true;
  const names = Object.fromEntries(choice.party.map(id => [id, (choice.names[id] || "").trim()]).filter(([, n]) => n));
  const body = { name: choice.name.trim() || "New campaign", questBook: choice.questBook, heroSets: choice.heroSets, party: choice.party, names };
  try {
    const r = await fetch("/api/campaigns", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (r.ok && j.ok) return;                            // every board reloads into the new campaign
    say(j.message || `The server said no (${r.status}).`);
  } catch (e) { say("The game server is not answering."); }
  started(false);
  $("ncNext").disabled = false;
}
$("ncNext").addEventListener("click", next);

export { back as newCampaignBack, openNewCampaign };
