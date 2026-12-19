// board/turn.js: Turn flow: moving the hero and the escorted ally along the server's paths, doors, attacks,
// requests and defense rolls.
// Split out of the single board.js (issue #8); the modules share state through core.js.
import { act, busyWhile, K, S, safeRender, send, T, TOPT, ui } from "./core.js";
import { pendingReady } from "./fx.js";

// ---------- Movement ----------
// The pause between one square and the next as a hero or ally walks (Dave, 2 Dec 2026: 25% slower than the
// first 110 ms). The 3D view's glide per square (STEP_MS in js/board3d/anim.js) matches it.
const STEP_PAUSE = 140;
// S.options.turn.move = {ends: ["x,y"...], prev: {"x,y": "x,y"}}: where the hero can end the move, and the
// path to each square (follow prev back to the hero). The ally's move (options.turn.ally) has the same shape.
async function moveAlly(a, target) {
  if (ui.busy) return;
  const r = TOPT() && TOPT().ally;
  if (!r || !r.ends.includes(target)) return;
  const prev = r.prev;
  const steps = pathTo(prev, K(a.x,a.y), target);
  // busyWhile frees the board and redraws however this ends; safeRender keeps a drawing error from ending the walk
  // (issue #121).
  await busyWhile(async () => {
    for (let i = 0; i < steps.length; i++) {
      const [x,y] = steps[i].split(",").map(Number);
      if (!(await act("ally_step", { hero: S.active, ally: a.id, to: [x, y], last: i === steps.length - 1 }))) break;
      safeRender();
      if (!(S.turn && S.turn.allyLeft > 0) || S.turn.allyLeaveBlock) break;    // a trap sprang under him
      await new Promise(r => setTimeout(r, T(STEP_PAUSE)));
    }
  });
}
function pathTo(prev, from, to) {
  const out = []; let k = to;
  while (k && k !== from) { out.unshift(k); k = prev[k]; }
  return out;
}


// ---------- Turn flow ----------
const aliveOrder = () => S.order.filter(id => S.heroes[id].alive);
function endTurn() { ui.selected = null; return send("end_turn", { hero: S.active }); }
function rollMove() { return send("start_move", { hero: S.active }); }
function startMove() { return send("start_move", { hero: S.active }); }
function useAbility(ability, target) {
  const args = { hero: S.active, ability };
  if (target) args.target = target;
  return send("use_ability", args);
}
async function moveHero(target) {
  if (ui.busy) return;
  const hid = S.active, h = S.heroes[hid];
  const r = TOPT() && TOPT().move;
  if (!r || !r.ends.includes(target)) return;
  const prev = r.prev;
  const steps = pathTo(prev, K(h.x,h.y), target);
  await busyWhile(async () => {
    for (let i = 0; i < steps.length; i++) {
      const [x,y] = steps[i].split(",").map(Number);
      if (!(await act("step", { hero: hid, to: [x, y], last: i === steps.length - 1 }))) break;
      safeRender();
      if (S.active !== hid || !S.turn || (!(S.turn.moveLeft > 0) && !(S.turn.freeSteps > 0)) || S.turn.leaveBlock) break;
      await new Promise(r => setTimeout(r, T(STEP_PAUSE)));
    }
  });
}
function undoMove() { return send("undo_move", { hero: S.active }); }
async function openDoor(key) {
  // The server opens it and reveals both sides (it knows what is behind the door; the board does not).
  await busyWhile(() => act("open_door", { hero: S.active, key }));
}
function attack(mid) { return send("attack", { hero: S.active, monster: mid }); }
function request(kind) { return send("request", { hero: S.active, kind }); }
function defend(pid) {
  // The Defend button stays locked until this attack's animation has played (pendingReady).
  if (!(S.pending||[]).length || S.pending[0].id !== pid || !pendingReady(pid)) return;
  return send("defend", { pid });
}

export { aliveOrder, attack, defend, endTurn, moveAlly, moveHero, openDoor, pathTo, request, rollMove, startMove, undoMove, useAbility };
