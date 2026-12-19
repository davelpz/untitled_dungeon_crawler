// phone/attack.js: the Attack screen (issue #106, step 2): the player holds their Attack dice and throws them at a
// monster (dice3d.js), the dice land on the server's roll, then the monster's Defend dice drop in, each black shield
// knocks out one of the hero's skulls, and the skulls left strike the monster's hearts: "-1 Body", "Slain!" or
// "Blocked!".
//
// What it owns: that one screen, from the dice in hand until the player is back at their turn, and the Potion of
// Battle's choice in between (reroll every die, or keep the roll). Holding, throwing, the flying tokens and the result
// come from throw.js (shared with the Defend screen).
//
// What it does not own: the attack. The server rolls (the "attack" intent, then "finish_attack" for the potion's
// choice, sent through ``act``) and checks everything; the dice land on the server's "attack" event in S.fx (ev.atk,
// ev.def, ev.hits, ev.dmg, ev.kill, ev.left), or on turn.attackRoll.atk while the potion's choice waits. An attack
// rolled with the mouse on the big screen throws these dice by themselves, so the player still sees their roll.
import { esc, HERO_META, hpOf, maxHpOf, S } from "../board/core.js";
import { die, hearts, heroArt, icon, medal, monsterArt } from "./art.js";
import { diceSound } from "./dice3d.js";
import { theMonster } from "./defend.js";
import { buzz, cap, ThrowScreen, wait } from "./throw.js";

const RED = "#e04a4a";
const ARRIVE_MS = 230;          // between the monster's Defend dice dropping in
const POTION = "Potion of Battle";

// "Attack the Orc", "Shoot the Orc", "Throw your Dagger at the Orc".
function attackTitle(how, weapon, mon) {
  const who = theMonster(mon);
  if (how === "shoot") return `Shoot ${who}`;
  if (how === "throw") return `Throw your ${weapon} at ${who}`;
  return `Attack ${who}`;
}

class AttackThrow extends ThrowScreen {
  // hid: the attacking hero; att: {mid, weapon, how, dice} from S.options (turn.attacks), or, replaying an attack
  // rolled on the big screen, the server's event. act(name, args): sends an intent, resolves to true when taken.
  constructor(app, hid, att, { act, onDone, replay = null }) {
    super(app, { onDone });
    this.hid = hid; this.act = act;
    this.diceWord = "Attack";
    this.mid = replay ? replay.d.id : att.mid;
    this.weapon = att.weapon || null; this.how = att.how || "melee";
    const m = (S.monsters || {})[this.mid];
    const ref = replay ? replay.d : m;
    this.mon = ref ? { t: ref.t, name: ref.name, titled: ref.titled } : null;
    this.n = replay ? ((replay.d6 || []).length || (replay.atk || []).length || 1) : (att.power ?? att.dice ?? 1);
    this.accuracy = replay ? (replay.accuracy ?? 0) : (att.accuracy ?? ((S.heroes[hid] || {}).accuracy ?? 0));
    this.evasion = m ? (m.evasion ?? 10) : (replay ? (replay.evasion ?? 10) : 10);
    this.armor = m ? (m.armor ?? 0) : (replay ? (replay.armor ?? 0) : 0);
    this.maxBody = (m && maxHpOf(m)) || 1;
    this.body = replay ? Math.min(this.maxBody, (replay.left ?? 0) + (replay.dmg || 0)) : (m ? hpOf(m) : 1);
    this.defend = m ? m.defend : null;
    this.landed = null;               // the dice on the table once thrown (kept for the potion's choice)
    this.build();
    this.startTray();
    if (replay) this.resolve(replay);
    else this.setState("ready");
  }

  build() {
    const hm = HERO_META[this.hid] || {};
    const what = this.weapon && this.weapon !== "fists" ? this.weapon : "Bare hands";
    this.app.innerHTML = `<section class="screen attack live" data-mid="${esc(this.mid)}">
      <header class="foe">${medal(monsterArt(this.mon), 52, { ring: RED, glow: "rgba(224,74,74,.5)" })}
        <div class="who"><b>${esc(cap(attackTitle(this.how, this.weapon, this.mon)))}</b>
          <div class="row hearts">${hearts(this.body, this.maxBody, 18)}</div></div>
        <div class="foedice" aria-label="Its Defend dice"></div></header>
      <div class="tray" aria-label="Your Attack dice"><div class="trayhint"></div><div class="pop" aria-live="polite"></div></div>
      <footer class="me">${medal(heroArt(this.hid), 46)}<div class="who"><b>${esc(hm.label || this.hid)}</b>
          <small>${icon("sword", 14, "#ff8f86")} ${esc(what)} · 1d20+${this.accuracy} · ${this.n}d6</small></div>
        <button type="button" class="btn blood rollbtn" data-act="throw" disabled>Strike</button></footer>
    </section>`;
    this.hint("");
  }

  stateText(s) {
    if (s === "ready") return `Hold your ${this.n} Attack ${this.n === 1 ? "die" : "dice"}, then flick ${this.n === 1 ? "it" : "them"} at ${theMonster(this.mon)}`;
    return super.stateText(s);
  }

  // One throw: the attack itself, or the potion's reroll.
  submit() {
    if (this.rerolling) return this.act("finish_attack", { hero: this.hid, reroll: true });
    const args = { hero: this.hid, monster: this.mid };
    if (this.weapon) args.weapon = this.weapon;
    return this.act("attack", args);
  }

  // main.js, when the reply holds turn.attackRoll (the hero carries a Potion of Battle): the dice land on that roll,
  // then the player rerolls or keeps it.
  async rolled(atk) {
    if (this.thrown || this.state === "done") return;
    this.thrown = true;
    this.setState("throwing");
    this.landed = await this.tray.throw(atk, this.flick);
    if (this.state === "done") return;
    this.state = "choose";
    const sk = atk.filter(f => f === "skull").length;
    this.hint(`${sk} skull${sk === 1 ? "" : "s"}. Drink the ${POTION} to roll every die again?`);
    this.$(".me").insertAdjacentHTML("beforeend", `<div class="choose">
      <button type="button" class="btn brass" data-act="reroll">${icon("flask", 18)} Reroll</button>
      <button type="button" class="btn blood" data-act="keep">Keep ${sk}</button></div>`);
  }

  // The potion's choice (main.js): reroll picks the dice up again and throws them at once; keep sends the roll on, and
  // the monster defends against the dice already on the table.
  async choose(reroll) {
    if (this.state !== "choose") return;
    const box = this.$(".choose"); if (box) box.remove();
    if (reroll) {
      this.rerolling = true; this.thrown = false; this.landed = null;
      this.tray.hold(this.n);
      this.setState("ready");
      return this.go();
    }
    this.state = "sending";
    const ok = await this.act("finish_attack", { hero: this.hid, reroll: false });
    if (!ok && this.state === "sending") this.state = "choose";
  }

  // The server's "attack" event (main.js, from S.fx): the dice land on ev.atk (unless they are already down: the
  // potion's roll kept), then the monster defends.
  async resolve(ev) {
    if (this.state === "done" || this.resolving) return;
    this.resolving = true;
    if (this.state !== "throwing") this.setState("throwing");
    if (ev.d20 != null) {
      await this.outcomeGdd(ev);
      return;
    }
    const landed = this.landed || await this.tray.throw(ev.atk || [], this.flick);
    if (this.state === "done") return;
    await this.outcome(landed, ev);
  }

  async outcomeGdd(ev) {
    this.state = "outcome";
    const box = this.$(".foedice");
    const rollInfo = `d20(${ev.d20})+${ev.accuracy}=${ev.hitTotal} vs Eva ${ev.evasion}`;
    // Stage 1: Hit Check (d20)
    if (box) box.innerHTML = `<span class="rdie wide">${ev.d20}</span>`;
    this.hint(rollInfo);
    diceSound("clack", 0.8);
    await wait(420);
    if (!this.app.isConnected) return;
    // Stage 2: Damage Check (Xd6) on hit
    const d6 = ev.d6 || [];
    if (ev.hit && d6.length) {
      this.hint(ev.crit ? "CRITICAL HIT! Rolling damage..." : "HIT! Rolling damage...");
      for (const v of d6) {
        await wait(ARRIVE_MS);
        if (!this.app.isConnected) return;
        if (box) box.insertAdjacentHTML("beforeend", `<span class="rdie sm in">${v}</span>`);
        diceSound("clack", 0.9);
      }
      await wait(240);
      if (!this.app.isConnected) return;
    }
    const who = cap(theMonster(this.mon));
    const row = this.$(".foe .hearts");
    if (ev.hit && ev.dmg > 0) {
      const after = Math.max(0, ev.left ?? (this.body - ev.dmg));
      if (row) row.innerHTML = hearts(after, this.maxBody, 18, Math.min(ev.dmg, this.maxBody - after));
      diceSound("hit"); buzz(50);
      this.shake();
    }
    const d6Sum = d6.reduce((a, b) => a + b, 0);
    const dmgInfo = d6.length > 1 ? `${d6Sum}(${d6.join("+")})` : `${d6Sum}`;
    if (!ev.hit) {
      this.result("Missed!", rollInfo, false);
    } else if (ev.kill) {
      const m = this.$(".foe .medal"); if (m) m.classList.add("gone");
      this.result(ev.crit ? "Critical Kill!" : "Slain!", `${esc(who)} destroyed (${dmgInfo} → ${ev.dmg} dmg)`, false);
      diceSound("block");
    } else {
      const armTxt = ev.crit ? "ignores Armor" : (ev.armor ? `-${ev.armor} Arm` : "");
      this.result(ev.crit ? `CRIT -${ev.dmg}` : `-${ev.dmg} HP`, `${dmgInfo}${armTxt ? " " + armTxt : ""} = ${ev.dmg} dmg · ${ev.left} left`, true);
    }
  }

  // What the dice did. The hero's skulls glow; the monster's Defend dice drop in, each black shield flies at a skull and
  // knocks it out; the skulls left strike the monster's hearts, one Body each (ev.dmg, the server's count: a statue
  // takes none).
  async outcome(landed, ev) {
    this.state = "outcome";
    await wait(260);
    for (const d of landed) d.el.classList.add(d.face === "skull" ? "glow-skull" : "dim");
    const skulls = landed.filter(d => d.face === "skull");
    const box = this.$(".foedice");
    const def = ev.def || [];
    for (const f of def) {
      await wait(ARRIVE_MS);
      if (!box.isConnected) return;
      box.insertAdjacentHTML("beforeend", die(f, 36, f === "black" ? { mark: "#9a8fb0" } : { dim: true }).replace('class="die', 'class="die in'));
      diceSound("clack", 0.6);
    }
    await wait(def.length ? 260 : 0);
    const shields = [...box.children].filter((_, i) => def[i] === "black");
    const blocked = Math.max(0, (ev.hits || 0) - (ev.dmg || 0));
    let used = 0;
    for (const sh of shields) {
      if (used >= blocked || !skulls[used]) break;
      await this.fly("black", sh, skulls[used].el);
      skulls[used].el.classList.remove("glow-skull"); skulls[used].el.classList.add("dim");
      diceSound("clang"); buzz(20);
      used++;
      await wait(150);
    }
    for (; used < blocked && skulls[used]; used++) { skulls[used].el.classList.remove("glow-skull"); skulls[used].el.classList.add("dim"); }
    let body = this.body;
    const row = this.$(".foe .hearts");
    for (let i = 0; i < (ev.dmg || 0); i++) {
      const s = skulls[blocked + i];
      if (s) await this.fly("skull", s.el, row, 400);
      body = Math.max(0, body - 1);
      row.innerHTML = hearts(body, this.maxBody, 18, Math.min(i + 1, this.maxBody - body));
      diceSound("hit"); buzz(50);
      this.shake();
      await wait(120);
    }
    const who = cap(theMonster(this.mon));
    if (ev.kill) {
      const m = this.$(".foe .medal"); if (m) m.classList.add("gone");
      this.result("Slain!", `${esc(who)} is destroyed`, false);
      diceSound("block");
    } else if (ev.dmg) this.result(`-${ev.dmg}`, `BODY · ${ev.left} left`, true);
    else if (ev.hits) this.result("Blocked!", `${esc(who)} blocked ${ev.hits === 1 ? "your skull" : `all ${ev.hits} skulls`}`, false);
    else this.result("Missed!", "No skulls this time", false);
  }
}

export { AttackThrow, attackTitle };
