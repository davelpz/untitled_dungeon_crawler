// phone/defend.js: the Defend screen while an attack plays out (issue #106): the monster's skulls drop in, the player
// holds their Defend dice and throws them (dice3d.js), the dice land on the server's roll, then each white shield
// knocks out a skull and the skulls left strike the hero's hearts.
//
// What it owns: that one screen, from the attack until the player is back at their hero: its markup and the outcome's
// animation. Holding, throwing, the flying tokens and the result come from throw.js (shared with the Attack screen).
// It keeps the screen while it plays (main.js does not redraw over it, so a new state from the server cannot wipe a
// throw half way).
//
// What it does not own: the defense itself. The server rolls (the "defend" intent, sent through ``send``); what the
// dice show comes from the server's "defend" event in S.fx (ev.def, ev.hits, ev.dmg, ev.left, ev.fell), which main.js
// hands over with resolve(). When the defense was rolled on the big screen instead, the same event throws the dice by
// itself, so the player still sees their roll.
import { esc, HERO_META, OPT, S } from "../board/core.js";
import { monsterPhrase } from "../shared.js";
import { die, hearts, heroArt, medal, monsterArt } from "./art.js";
import { diceSound } from "./dice3d.js";
import { buzz, cap, ThrowScreen, wait } from "./throw.js";

const RED = "#e04a4a";
const ARRIVE_MS = 260;          // between the monster's skulls dropping in

function theMonster(m) {
  return m ? monsterPhrase(m, monsterArt(m).name) : "a monster";
}

class DefendThrow extends ThrowScreen {
  // hid: the hero attacked; att: the pending attack {id, mid, hits} (or, replaying a defense rolled elsewhere, the
  // server's event). send(pid): sends the defense, resolves to true when the server took it. onDone(): back to the hero.
  constructor(app, hid, att, { send, onDone, replay = null }) {
    super(app, { onDone });
    this.hid = hid; this.pid = att.id || att.pid; this.send = send;
    this.diceWord = "Defend";
    const mon = replay ? replay.a : (S.monsters || {})[att.mid];
    this.mon = mon ? { t: mon.t, name: mon.name, titled: mon.titled } : null;
    this.hits = replay ? replay.hits : att.hits;
    const h = S.heroes[hid];
    this.n = replay ? (replay.def || []).length : ((OPT().defendDice || {})[this.pid] ?? h.defend);
    this.body = replay ? Math.min(h.maxBody, (replay.left ?? h.body) + (replay.dmg || 0)) : h.body;
    this.maxBody = h.maxBody;
    this.ev = null;
    this.build();
    this.startTray();
    // Once the skulls are in: throw at once if the roll is already known (a replay, or the big screen defended while
    // they dropped in), else wait for the player.
    this.arrive().then(() => {
      const ev = this.ev || replay;
      this.ev = null;
      if (ev) this.resolve(ev);
      else if (this.state === "arriving") this.setState("waiting");
    });
  }

  build() {
    const who = theMonster(this.mon), hm = HERO_META[this.hid] || {};
    this.app.innerHTML = `<section class="screen defend live" data-pid="${esc(this.pid)}">
      <header class="foe">${medal(monsterArt(this.mon), 52, { ring: RED, glow: "rgba(224,74,74,.5)" })}
        <div class="who"><b>${esc(cap(who))} attacks you</b><small>${this.hits ? `It rolled ${this.hits} skull${this.hits === 1 ? "" : "s"}` : "It rolled no skulls"}</small></div>
        <div class="foedice" aria-label="${this.hits} skulls"></div></header>
      <div class="tray" aria-label="Your Defend dice"><div class="trayhint"></div><div class="pop" aria-live="polite"></div></div>
      <footer class="me">${medal(heroArt(this.hid), 46)}<div class="who"><b>${esc(hm.label || this.hid)}</b><div class="row hearts">${hearts(this.body, this.maxBody, 20)}</div></div>
        <button type="button" class="btn brass rollbtn" data-act="throw" disabled>Roll ${this.n}</button></footer>
    </section>`;
    this.hint("");
  }

  stateText(s) { return s === "arriving" ? `${cap(theMonster(this.mon))} strikes…` : super.stateText(s); }
  submit() { return this.send(this.pid); }

  // The monster's skulls drop in one by one (what it rolled), with a clack each.
  async arrive() {
    this.setState("arriving");
    const box = this.$(".foedice");
    for (let i = 0; i < this.hits; i++) {
      await wait(ARRIVE_MS);
      if (!box.isConnected) return;
      box.insertAdjacentHTML("beforeend", die("skull", 38, { mark: RED }).replace('class="die', 'class="die in'));
      diceSound("clack", 0.7);
    }
  }

  // main.js: the Defend dice wake (the big screen has played the blow).
  setReady(ready) {
    if (ready && this.state === "waiting") this.setState("ready");
  }

  // The server's "defend" event for this attack (main.js, from S.fx): throw the dice onto its roll.
  async resolve(ev) {
    if (this.state === "arriving") { this.ev = ev; return; }    // thrown once the skulls are in (the constructor)
    if (this.thrown || this.state === "done") return;
    this.thrown = true;
    this.setState("throwing");
    const landed = await this.tray.throw(ev.def || [], this.flick);
    await this.outcome(landed, ev);
  }

  // What the dice did. White shields knock out skulls; whatever else the server let off (ev.hits - ev.dmg beyond the
  // shields) just fades; the skulls left strike, one Body each (ev.dmg, the server's count).
  async outcome(landed, ev) {
    this.state = "outcome";
    await wait(280);
    const skulls = [...this.$(".foedice").children];
    const blocked = Math.max(0, (ev.hits || 0) - (ev.dmg || 0));
    let used = 0;
    for (const d of landed) if (d.face !== "white") d.el.classList.add("dim");
    for (const d of landed.filter(x => x.face === "white")) {
      d.el.classList.add("glow-shield");
      const target = skulls[used];
      if (!target || used >= blocked) continue;
      await this.fly("white", d.el, target);
      target.classList.add("broken");
      diceSound("clang"); buzz(20);
      used++;
      await wait(160);
    }
    for (; used < blocked && used < skulls.length; used++) skulls[used].classList.add("broken");
    let body = this.body;
    for (let i = 0; i < (ev.dmg || 0); i++) {
      const s = skulls[blocked + i];
      if (s) { s.classList.add("strike"); await wait(140); await this.fly("skull", s, this.$(".hearts"), 420); }
      body = Math.max(0, body - 1);
      this.$(".hearts").innerHTML = hearts(body, this.maxBody, 20, i + 1);
      diceSound("hit"); buzz(60);
      this.shake();
      await wait(120);
    }
    if (ev.fell) this.result("Fallen!", "Only healing magic can save you now", true);
    else if (ev.dmg) this.result(`-${ev.dmg}`, "BODY", true);
    else {
      this.result("Blocked!", ev.hits ? `${blocked} of ${ev.hits} skull${ev.hits === 1 ? "" : "s"}` : "No skulls", false);
      diceSound("block");
    }
  }
}

export { DefendThrow, theMonster };
