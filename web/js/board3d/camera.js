// board3d/camera.js: moving the camera: orbiting, focusing and following the active hero, the shake on a big blow,
// zooming, and remembering the camera per browser. The camera and orbit controls themselves are in core.js.
// Split out of board3d.js (issue #77).

import * as THREE from "three";
import { H, W } from "../layout.js";
import { camera, controls, opt, pace, reducedMotion, S, wake } from "./core.js";

let orbitAnim = null;
function orbit(by) {                       // orbit by `by` radians around the target, eased
  const off = camera.position.clone().sub(controls.target);
  orbitAnim = { from: Math.atan2(off.x, off.z), to: Math.atan2(off.x, off.z) + by, t0: performance.now() };
}
function focusActive() {
  const h = S && S.active && S.heroes[S.active];
  if (!h) return;
  const to = new THREE.Vector3(h.x + .5, 0, h.y + .5);
  const shift = to.clone().sub(controls.target);
  controls.target.add(shift);
  camera.position.add(shift);
  const off = camera.position.clone().sub(controls.target);
  if (off.length() > 9) camera.position.copy(controls.target).add(off.setLength(9));
}
// Follow (issue #59, opt.follow, the Settings screen's "Camera follows the action"): when a hero's turn starts the
// camera glides over to them, and while they walk it glides along whenever they get more than FOLLOW_SLACK
// squares from the spot it looks at, so a short step does not swing the view. Only the spot looked at moves:
// the angle and zoom the player chose stay. Never while the player is dragging the camera, never on Zargon's
// turn. prefers-reduced-motion jumps instead of gliding.
const FOLLOW_SLACK = 3.5;
let panAnim = null, dragging = false, followed = { active: null, round: null };
function panTo(x, z, ms = 650) {
  const to = new THREE.Vector3(Math.max(0, Math.min(W, x)), controls.target.y, Math.max(0, Math.min(H, z)));
  if (reducedMotion()) { const d = to.clone().sub(controls.target); controls.target.add(d); camera.position.add(d); saveCamera(); wake(); return; }
  panAnim = { from: controls.target.clone(), to, t0: performance.now(), dur: pace(ms) };
  wake(ms + 100);
}
function follow() {
  if (!opt.follow || !S || S.phase !== "heroes" || dragging || !framed) return;
  const h = S.active && S.heroes && S.heroes[S.active];
  if (!h || !h.alive) return;
  const newTurn = followed.active !== S.active || followed.round !== S.round;
  followed = { active: S.active, round: S.round };
  const goal = panAnim ? panAnim.to : controls.target;
  if (newTurn || Math.hypot(h.x + .5 - goal.x, h.y + .5 - goal.z) > FOLLOW_SLACK) panTo(h.x + .5, h.y + .5);
}
// Watch (Dave, 11 Dec 2026: in Quest 10 the heroes are spread all over the dungeon, and Zargon's monsters fought
// off screen): before a monster walks or attacks, the camera glides to board point (x, z) if it is more than
// FOLLOW_SLACK squares from the spot looked at. The same setting as follow, the same rules (never while the player
// drags, angle and zoom kept). Returns how long the glide takes in ms (0: no glide), so the caller can wait.
const WATCH_MS = 500;
function watch(x, z) {
  if (!opt.follow || dragging || !framed) return 0;
  const goal = panAnim ? panAnim.to : controls.target;
  if (Math.hypot(x - goal.x, z - goal.z) <= FOLLOW_SLACK) return 0;
  panTo(x, z, WATCH_MS);
  return reducedMotion() ? 0 : pace(WATCH_MS);
}
// Each frame: carry the camera along a glide (target and camera move together, so the view keeps its angle).
function stepPan(now) {
  if (!panAnim) return;
  const k = Math.min(1, (now - panAnim.t0) / panAnim.dur), e = k * k * (3 - 2 * k);
  const want = panAnim.from.clone().lerp(panAnim.to, e), d = want.sub(controls.target);
  controls.target.add(d); camera.position.add(d);
  if (k >= 1) { panAnim = null; saveCamera(); }
}
// Shake (issue #59): a big blow (2 or more Body, a kill, a hero falling) jolts the camera for a moment. The
// offset is added just for the drawing and taken off again, so the camera itself never drifts.
let shakeAnim = null;
function shake(power = 1) {
  if (reducedMotion()) return;
  shakeAnim = { t0: performance.now(), dur: pace(380), amp: .07 * Math.min(2, power) };
  wake(450);
}
function shakeOffset(now) {
  if (!shakeAnim) return null;
  const k = (now - shakeAnim.t0) / shakeAnim.dur;
  if (k >= 1) { shakeAnim = null; return null; }
  const a = shakeAnim.amp * (1 - k) * (1 - k);
  return new THREE.Vector3(Math.sin(now / 17) * a, Math.sin(now / 23 + 1) * a * .6, Math.cos(now / 19) * a);
}
function setView(azDeg, polarDeg, dist, tx, tz) {    // for screenshots: window.b3d.setView(...)
  if (tx != null) controls.target.set(tx, 0.3, tz);
  const az = azDeg * Math.PI / 180, po = polarDeg * Math.PI / 180;
  camera.position.set(controls.target.x + dist * Math.sin(po) * Math.sin(az), controls.target.y + dist * Math.cos(po), controls.target.z + dist * Math.sin(po) * Math.cos(az));
  controls.update();
}
// Each frame: carry on an eased orbit (orbit()).
function stepOrbit(now) {
  if (!orbitAnim) return;
  const k = Math.min(1, (now - orbitAnim.t0) / 450), e = k * k * (3 - 2 * k);
  const a = orbitAnim.from + (orbitAnim.to - orbitAnim.from) * e;
  const off = camera.position.clone().sub(controls.target);
  const r = Math.hypot(off.x, off.z);
  camera.position.set(controls.target.x + r * Math.sin(a), camera.position.y, controls.target.z + r * Math.cos(a));
  if (k >= 1) { orbitAnim = null; saveCamera(); }
}
controls.addEventListener("change", () => wake());
controls.addEventListener("start", () => { dragging = true; panAnim = null; });   // the player takes the camera
controls.addEventListener("end", () => { dragging = false; saveCamera(); });

// The camera is remembered per browser (localStorage, under the key init was given).
let cameraKey = null;
function saveCamera() {
  if (!cameraKey) return;
  const p = camera.position, t = controls.target;
  try { localStorage.setItem(cameraKey, JSON.stringify({ p: [p.x, p.y, p.z], t: [t.x, t.y, t.z] })); } catch (e) { /* private mode */ }
}
function loadCamera() {
  try {
    const c = JSON.parse(localStorage.getItem(cameraKey) || "null");
    if (!c || c.p.length !== 3 || c.t.length !== 3) return false;
    camera.position.set(...c.p); controls.target.set(...c.t); controls.update();
    return true;
  } catch (e) { return false; }
}
let framed = false;                       // the camera has been placed (restored, or framed on the first state)
let lastZone = null;
// init: where to remember the camera; restores it from there if it was saved.
function restoreCamera(key) { cameraKey = key; framed = !!key && loadCamera(); }
// After a new game/state: the first one frames the active hero (and switching zones re-frames cleanly),
// unless a remembered camera was restored; after that the camera follows.
function frameOrFollow() {
  const z = (S && S.zone) || null;
  const zoneChanged = framed && z !== lastZone && (z !== null || lastZone !== null);
  lastZone = z;
  if ((!framed || zoneChanged) && S) { framed = true; focusActive(); saveCamera(); followed = { active: S.active, round: S.round }; }
  else follow();
}
function orbitBy(by) { orbit(by); wake(); }
function focus() { focusActive(); saveCamera(); wake(); }
// Zoom in (k < 1) or out (k > 1), keeping the point looked at.
function zoomBy(k) {
  const off = camera.position.clone().sub(controls.target);
  off.setLength(Math.max(controls.minDistance, Math.min(controls.maxDistance, off.length() * k)));
  camera.position.copy(controls.target).add(off);
  controls.update(); saveCamera(); wake();
}

export { focus, follow, frameOrFollow, watch, orbitAnim, orbitBy, panAnim, restoreCamera, setView, shake, shakeAnim, shakeOffset, stepOrbit, stepPan, zoomBy };
