// phone/alert.js: getting a player's attention (issue #106): a sound, a flash of the screen, and a buzz.
//
// What it owns: the phone's sound (on or off, remembered on the phone), unlocking it, and the alert itself. What it
// does not: decide when to alert (main.js does, on a new attack or the start of the player's turn).
//
// Most players will hold iPhones (Dave, 17 Dec 2026), and an iPhone ignores navigator.vibrate, so the sound and the
// flash are the signal and the buzz is a bonus on Android. The sounds are made here with Web Audio, not loaded from
// web/sounds/ (the board's .ogg clips do not play in every iPhone browser). A browser plays nothing until the page
// has been tapped: the tap that picks a hero unlocks the sound (unlock()), and after a reload the first tap anywhere
// does (main.js shows "Tap for sound" until then).
const KEY = "bs.phone.sound";
let on = true;
try { on = localStorage.getItem(KEY) !== "off"; } catch (e) { /* private mode: sound stays on */ }
let ac = null;

function context() {
  if (ac) return ac;
  const AC = window.AudioContext || window.webkitAudioContext;
  ac = AC ? new AC() : null;
  return ac;
}
// Called from a tap: lets the page make sound from now on. Safe to call on every tap.
function unlock() {
  const a = context();
  if (a && a.state !== "running") a.resume().catch(() => {});
}
// Whether a tap is still needed before a sound can play (the page was reloaded since the last tap).
const needsTap = () => on && !!context() && ac.state !== "running";
const soundOn = () => on;
function setSound(v) {
  on = !!v;
  try { localStorage.setItem(KEY, on ? "on" : "off"); } catch (e) { /* not remembered: fine */ }
}

// A note: frequency f (Hz) from t seconds on, for d seconds, through a soft attack and a long fade.
function note(a, f, t, d, type, gain) {
  const o = a.createOscillator(), g = a.createGain(), lp = a.createBiquadFilter();
  o.type = type; o.frequency.setValueAtTime(f, a.currentTime + t);
  lp.type = "lowpass"; lp.frequency.value = 2400;
  g.gain.setValueAtTime(0.0001, a.currentTime + t);
  g.gain.exponentialRampToValueAtTime(gain, a.currentTime + t + 0.02);
  g.gain.exponentialRampToValueAtTime(0.0001, a.currentTime + t + d);
  o.connect(lp).connect(g).connect(a.destination);
  o.start(a.currentTime + t); o.stop(a.currentTime + t + d + 0.05);
}
// "attack": a low war horn, two notes falling. "turn": a bright rising chime.
const TUNES = {
  attack: a => { note(a, 146.8, 0, 0.45, "sawtooth", 0.18); note(a, 147.6, 0, 0.45, "sawtooth", 0.12); note(a, 110, 0.38, 0.7, "sawtooth", 0.2); note(a, 110.6, 0.38, 0.7, "sawtooth", 0.14); },
  turn: a => { note(a, 659.3, 0, 0.5, "triangle", 0.22); note(a, 880, 0.16, 0.6, "triangle", 0.2); note(a, 1318.5, 0.32, 0.9, "sine", 0.12); },
};
const BUZZ = { attack: [220, 90, 220], turn: [120, 80, 120] };

// Alert the player: kind "attack" (red flash, horn) or "turn" (gold flash, chime).
function alertPlayer(kind) {
  const f = document.getElementById("flash");
  if (f) { f.className = ""; void f.offsetWidth; f.className = `on ${kind}`; }
  if (navigator.vibrate) { try { navigator.vibrate(BUZZ[kind] || 200); } catch (e) { /* not allowed: fine */ } }
  const a = on && context();
  if (a && a.state === "running" && TUNES[kind]) TUNES[kind](a);
}

// The audio context for other sounds (the dice, dice3d.js), or null while the sound is off or not unlocked yet.
function audio() {
  const a = on && context();
  return a && a.state === "running" ? a : null;
}

export { alertPlayer, audio, needsTap, setSound, soundOn, unlock };
