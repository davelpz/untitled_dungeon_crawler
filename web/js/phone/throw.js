// phone/throw.js: what the phone's dice screens share (issue #106): the Defend screen (defend.js) and the Attack screen
// (attack.js) both put the player's dice on a tray, let them hold and flick the dice, land them on the server's roll,
// fly shields and skulls about, and end on a big result with a Back button.
//
// What it owns: the screen's life (from the dice in hand to Back), the touches on the tray, the flying tokens, the
// result line, and tidying up. A subclass builds the markup, says what one throw sends (submit) and plays its own
// outcome. What it does not own: the roll. The server rolls; main.js hands each screen the server's event.
import { cap } from "../shared.js";
import { faceSvg } from "./art.js";
import { DiceTray } from "./dice3d.js";

const BACK_MS = 6500;           // the result stays up this long, then the hero comes back
const wait = ms => new Promise(r => setTimeout(r, ms));
const buzz = ms => { if (navigator.vibrate) { try { navigator.vibrate(ms); } catch (e) { /* fine */ } } };
const FLICK = { vx: 0, vy: -1300 };   // a tap on the Roll button throws the dice straight up the tray

class ThrowScreen {
  // app: the element the screen draws into (#app); onDone(): back to the hero. The subclass sets this.n (dice in the
  // hand) and calls build(), then startTray().
  constructor(app, { onDone }) {
    this.app = app; this.onDone = onDone;
    this.state = "ready";
    this.flick = FLICK;
    this.tray = null;
  }

  $(sel) { return this.app.querySelector(sel); }
  get done() { return this.state === "done"; }

  // The tray, with the dice waiting in the middle, and the touches on it.
  startTray() {
    this.tray = new DiceTray(this.$(".tray"), this.n > 3 ? 64 : 74);
    this.tray.hold(this.n);
    this.listen();
  }

  hint(text) { const el = this.$(".trayhint"); if (el) { el.textContent = text; el.style.opacity = text ? "1" : "0"; } }

  // The Roll button and the hint follow the state; the subclass adds its own words (stateText).
  setState(s) {
    this.state = s;
    const roll = this.$(".rollbtn");
    this.hint(this.stateText(s));
    if (roll) {
      roll.disabled = s !== "ready";
      roll.hidden = !["ready", "held", "sending", "arriving", "waiting"].includes(s);
    }
  }
  stateText(s) {
    return s === "ready" ? `Hold your ${this.n} ${this.diceWord} ${this.n === 1 ? "die" : "dice"}, then flick ${this.n === 1 ? "it" : "them"} up` : "";
  }

  listen() {
    const el = this.$(".tray");
    const at = e => { const r = el.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    el.addEventListener("pointerdown", e => {
      if (this.state !== "ready") return;
      el.setPointerCapture(e.pointerId);
      this.setState("held");
      this.tray.grab(...at(e));
    });
    el.addEventListener("pointermove", e => { if (this.state === "held") this.tray.move(...at(e)); });
    const letGo = () => { if (this.state === "held") this.go(this.tray.flick()); };
    el.addEventListener("pointerup", letGo);
    el.addEventListener("pointercancel", letGo);
  }

  // Let go (or the Roll button): send the throw (submit); the dice keep rattling in the hand until the server's roll
  // is back. Refused: the dice go back to waiting, and main.js shows why.
  async go(flick = FLICK) {
    if (this.state !== "held" && this.state !== "ready") return;
    this.flick = flick;
    this.setState("sending");
    const ok = await this.submit();
    if (!ok && this.state === "sending") { this.tray.hold(this.n); this.setState("ready"); }
  }
  submit() { return Promise.resolve(false); }
  // main.js on every redraw: whether the dice may wake yet (the Defend screen waits for the big screen's blow).
  setReady() { /* ready from the start */ }

  // A shield or a skull flying from one element to another, over everything (#fly).
  fly(face, fromEl, toEl, ms = 380) {
    const layer = document.getElementById("fly");
    if (!layer || !fromEl || !toEl || !fromEl.isConnected || !toEl.isConnected) return Promise.resolve();
    const c = el => { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };
    const a = c(fromEl), b = c(toEl);
    const t = document.createElement("div");
    t.className = `tok ${face === "skull" ? "skull" : "shield"}`;
    t.innerHTML = faceSvg(face, 22);
    layer.appendChild(t);
    const anim = t.animate([
      { transform: `translate(${a.x - 17}px, ${a.y - 17}px) scale(.6)` },
      { transform: `translate(${(a.x + b.x) / 2 - 17}px, ${Math.min(a.y, b.y) - 60}px) scale(1.25)`, offset: 0.5 },
      { transform: `translate(${b.x - 17}px, ${b.y - 17}px) scale(.9)` }], { duration: ms, easing: "ease-in-out" });
    // Done when the animation is, or a moment after it should have been (a hidden page may hold animations back).
    const late = new Promise(r => setTimeout(r, ms + 150));
    return Promise.race([anim.finished, late]).then(() => t.remove(), () => t.remove());
  }

  shake() { const tray = this.$(".tray"); tray.classList.remove("shake"); void tray.offsetWidth; tray.classList.add("shake"); }

  // The big result over the tray (``hurt``: red, else gold), then Back, and back by itself a little later.
  result(big, small, hurt) {
    const pop = this.$(".pop");
    pop.innerHTML = `<div class="big">${big}</div><div class="small">${small}</div>`;
    pop.className = `pop on ${hurt ? "hurt" : "safe"}`;
    this.$(".me").insertAdjacentHTML("beforeend", `<button type="button" class="btn stone backbtn" data-act="back">Back</button>`);
    this.backTimer = setTimeout(() => this.finish(), BACK_MS);
  }

  finish() {
    if (this.state === "done") return;
    this.destroy();
    this.state = "done";
    this.onDone();
  }

  destroy() {
    clearTimeout(this.backTimer);
    if (this.tray) this.tray.clear();
    const layer = document.getElementById("fly");
    if (layer) layer.innerHTML = "";
  }
}

export { buzz, cap, ThrowScreen, wait };
