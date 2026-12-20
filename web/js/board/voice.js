// board/voice.js: Reading aloud: the quest story, the combat call-outs and Zargon's narration.
// Split out of the single board.js (issue #8); the modules share state through core.js.
//
// Where the sound comes from: the game server makes it (hqgm/tts.py, Kokoro running on this machine; Dave,
// 7 Dec 2026: the browser voices sounded robotic). The board asks /api/tts/status once; if the server cannot
// speak (engine not installed, model files missing) or a clip fails, the browser's own voice says the line
// instead, as before. Only text the board already shows is ever sent, so nothing secret can be heard.
//
// Three voices (roles in data/voices.json): "story" reads the parchment and the ending scroll, "callout" the
// combat lines, "zargon" what Claude narrates as Zargon (state.speech, hqgm/rules/zargon.py speak()).
//
// Who waits for whom: the story is never interrupted; a call-out that arrives while it reads is dropped (as
// before), and a scroll that opens or closes takes none of Zargon's words away: they come after it (his parting line
// after Mentor's epilogue). Zargon's words wait their turn and are always said, and the board's animations wait for them
// (narrationDone: he announces his turn, then the monsters act). Call-outs queue behind Zargon, but only the
// newest one waits, and one that cannot start within CALLOUT_LATE of its dice landing is dropped: a line about
// what is already over is worse than none (Dave, 12 Dec 2026: Zargon told what had already happened).
import { $, heroName, S } from "./core.js";
import { fxWho } from "./fx.js";

// ---------- Where the sound comes from ----------
// ``server``: whether lines are made by the server now; ``serverOk``: whether it can. A player may prefer the
// browser's voice even when the server has one (the Settings screen, issue #70; localStorage "bs.voiceSource").
let server = null;                                    // null until /api/tts/status answers, then true or false
let serverOk = false;
let preferBrowser = false;
try { preferBrowser = localStorage.getItem("bs.voiceSource") === "browser"; } catch (e) {}
fetch("/api/tts/status").then(r => r.json()).then(j => { serverOk = !!j.ok; server = serverOk && !preferBrowser; })
  .catch(() => { server = false; }).finally(() => setVoiceBtn());
function canRead() { return "speechSynthesis" in window && typeof SpeechSynthesisUtterance === "function"; }
function canSpeak() { return !!server || canRead(); }

// Clips by role and text, fetched once and kept as blob URLs, so a prefetched clip plays at once and a
// repeated line (a common call-out) costs nothing. The oldest are let go past CLIP_MAX.
const CLIP_MAX = 80;
const clips = new Map();                              // "role|text" -> Promise<blob URL>
function clip(role, text) {
  const key = `${role}|${text}`;
  let p = clips.get(key);
  if (p) { clips.delete(key); clips.set(key, p); return p; }   // most recent last
  p = fetch(`/api/tts?role=${encodeURIComponent(role)}&text=${encodeURIComponent(text)}`)
    .then(r => { if (!r.ok) throw new Error(`tts ${r.status}`); return r.blob(); })
    .then(b => URL.createObjectURL(b));
  p.catch(() => clips.delete(key));                   // a failed clip is asked for again next time
  clips.set(key, p);
  while (clips.size > CLIP_MAX) {
    const [k, old] = clips.entries().next().value;
    clips.delete(k); old.then(u => URL.revokeObjectURL(u), () => {});
  }
  return p;
}
// Ask the server to make a clip now, before it is needed: the battle panel calls this when the dice start
// to roll, so the call-out is ready when they land.
function prefetch(text, role = "callout") { if (voiceOn && server && text) clip(role, text).catch(() => {}); }

// Long text goes to the server a sentence at a time: the first sentence plays while the next is being made,
// so a parchment starts reading at once instead of after the whole thing is spoken.
function sentences(text) {
  const raw = String(text).match(/[^.!?]+(?:[.!?]+["'’”)]*|$)\s*/g) || [];
  const out = [];
  for (const s of raw.map(x => x.trim()).filter(Boolean)) {
    if (out.length && out[out.length - 1].length < 30) out[out.length - 1] += " " + s;   // "Beware!" joins the next
    else out.push(s);
  }
  return out;
}

// ---------- Playing ----------
let gen = 0;                                          // bumped by stopAll(): a playing track sees it and quits
let audio = null;                                     // the <audio> playing now
let playing = null;                                   // the kind playing now: "story", "zargon", "callout" or null
const queue = [];                                     // tracks waiting: { kind, role, parts }
let reading = null;                                   // truthy while the story is being read
let track = null;                                     // the track being said

// The browser's voice, for when the server cannot speak. The best English voice it has: Edge's "Natural"
// voices sound far better than the plain Windows ones Chrome has.
function storyVoice() {
  const en = window.speechSynthesis.getVoices().filter(v => /^en(-|_|$)/i.test(v.lang));
  return en.find(v => /natural/i.test(v.name)) || en.find(v => /online|neural/i.test(v.name))
    || en.find(v => /en-GB/i.test(v.lang)) || en.find(v => v.default) || en[0] || null;
}
if (canRead()) window.speechSynthesis.getVoices();    // some browsers load their voice list on first ask
const BROWSER_TONE = { story: [0.9, 0.9], callout: [1.05, 0.9], zargon: [0.85, 0.6] };   // [rate, pitch]
function browserSay(role, text) {
  return new Promise(done => {
    if (!canRead()) return done();
    const u = new SpeechSynthesisUtterance(text);
    const v = storyVoice();
    if (v) { u.voice = v; u.lang = v.lang; }
    [u.rate, u.pitch] = BROWSER_TONE[role] || [1, 1];
    u.onend = u.onerror = () => done();
    window.speechSynthesis.speak(u);
  });
}

// One part: the server's clip if it can be had, else the browser's voice. Resolves when it has finished.
// play() is refused before the page has had a click (browsers' autoplay rule): then the part is silent,
// like the browser voice would be.
// ``by``: a call-out's deadline (performance.now()). If its clip is not ready by then it is not said at all
// (it is still made, for next time).
const LATE = Symbol("late");
async function playPart(role, text, myGen, by) {
  let url = null;
  if (server) {
    try {
      const c = clip(role, text);
      url = by ? await Promise.race([c, new Promise(res => setTimeout(() => res(LATE), Math.max(0, by - performance.now())))]) : await c;
    } catch (e) { url = null; }
  }
  if (myGen !== gen || url === LATE) return;
  if (by && performance.now() > by) return;
  if (!url) return browserSay(role, text);
  await new Promise(done => {
    const a = new Audio(url);
    audio = a;
    a.onended = a.onerror = a.onpause = () => done();
    a.play().catch(() => done());
  });
  if (audio && audio.src === url) audio = null;
}

async function playTrack(t) {
  const myGen = gen;
  playing = t.kind; track = t;
  if (t.kind === "story") reading = t;
  for (let i = 0; i < t.parts.length && myGen === gen; i++) {
    if (i === 0 && t.by && performance.now() > t.by) break;   // a call-out whose moment has passed
    const part = playPart(t.role, t.parts[i], myGen, i === 0 ? t.by : 0);   // asks for this part first ...
    if (server && t.parts[i + 1]) clip(t.role, t.parts[i + 1]).catch(() => {});   // ... then the next, made meanwhile
    await part;
  }
  if (myGen !== gen) return;                          // stopped: stopAll() has already tidied up
  playing = null; reading = null;
  next();
}
function next() { if (!playing && queue.length) playTrack(queue.shift()); }
// How long a call-out may wait to start after it is asked for (its dice landed): past this it is dropped.
const CALLOUT_LATE = 2000;
// Resolves when Zargon has nothing left to say: fx.js waits on it before each battle or move animation, so his
// narration of a turn comes before the monsters act, and their call-outs come with their dice. At most
// NARRATION_MAX, so a voice that never ends cannot hold up the game; at once when the voice is off.
const NARRATION_MAX = 30000;
function narrationDone() {
  const busy = () => playing === "zargon" || queue.some(q => q.kind === "zargon");
  if (!busy()) return Promise.resolve();
  const start = performance.now();
  return new Promise(res => {
    const tick = () => (busy() && performance.now() - start < NARRATION_MAX ? setTimeout(tick, 120) : res());
    tick();
  });
}
// Stop talking, but keep what Zargon still has to say (a line cut off starts again), and go on with ``first`` (the
// story) before it.
function stopExceptZargon(first) {
  const his = [...(playing === "zargon" ? [track] : []), ...queue.filter(q => q.kind === "zargon")];
  stopAll();
  if (first) first();
  queue.push(...his);
  next();
}
function stopAll() {
  gen++; queue.length = 0; playing = null; reading = null;
  if (audio) { const a = audio; audio = null; a.pause(); }   // its part ends; the track sees gen and quits
  if (canRead()) window.speechSynthesis.cancel();
}
function enqueue(kind, role, text) {
  if (!voiceOn || !canSpeak() || !text) return;
  const parts = sentences(text);
  if (!parts.length) return;
  const t = { kind, role, parts, by: kind === "callout" ? performance.now() + CALLOUT_LATE : 0 };
  if (kind === "callout") {
    if (playing === "story" || queue.some(q => q.kind === "story")) return;
    for (let i = queue.length - 1; i >= 0; i--) if (queue[i].kind === "callout") queue.splice(i, 1);
    if (server && !playing) clip(role, parts[0]).catch(() => {});
  }
  queue.push(t);
  next();
}

// ---------- The story ----------
function startReading() {
  const lines = [...$("qnLines").children].map(li => li.textContent).join(" ");   // an ending's rewards and fallen
  stopExceptZargon(() => enqueue("story", "story", `${$("qnTitle").textContent}. ${$("qnText").textContent} ${lines}`));
}
function stopReading() {
  if (!reading) return;
  stopExceptZargon();
}

// ---------- Zargon ----------
// state.speech = { id, text, ts }: what Claude said as Zargon (narrate, zargon_turn's narration). Every board
// with its voice on says each new id once; an old one is not replayed when the board is opened or reloaded.
let lastSpeechId;                                     // undefined until the first game/state is seen
function checkSpeech() {
  if (!S) return;
  const sp = S.speech, id = (sp && sp.id) || null;
  const first = lastSpeechId === undefined;
  if (id === lastSpeechId) return;
  lastSpeechId = id;                                  // null too: then Zargon's very first line is new
  if (!id || first || Date.now() - (sp.ts || 0) > 60000) return;
  enqueue("zargon", "zargon", sp.text);
}

// ---------- Call-outs ----------
// Short spoken lines at the big moments: monster attacks, hits, kills, a hero falling, traps, a wandering
// monster. Off by default and set per browser (localStorage), so with the board open on two screens only
// one talks. Lines are spoken when the dice land, never before. Browsers stay silent until the page has
// had a click; after the first click (a roll, a button) call-outs play by themselves.
let voiceOn = false;
try { voiceOn = localStorage.getItem("bs.voice") === "on"; } catch (e) {}
function setVoiceBtn() {
  const b = $("voiceBtn");
  b.classList.toggle("on", voiceOn); b.setAttribute("aria-pressed", String(voiceOn));
  b.title = voiceOn ? "Voice on: click to silence the voice" : "Voice off: click to hear Vaelen's story, call-outs and Malakor";
  b.setAttribute("aria-label", voiceOn ? "Voice on" : "Voice off");
  b.hidden = !canSpeak();
}
function setVoice(on) {
  voiceOn = !!on;
  try { localStorage.setItem("bs.voice", voiceOn ? "on" : "off"); } catch (e) {}
  if (!voiceOn) stopAll();
  setVoiceBtn();
  if (voiceOn) say("Voice on.");
}
$("voiceBtn").addEventListener("click", () => setVoice(!voiceOn));
// For the Settings screen: where the voice can come from, and which one is used.
function voiceSources() { return { server: serverOk, browser: canRead(), using: server ? "server" : "browser" }; }
function setVoiceSource(src) {
  preferBrowser = src === "browser";
  try { localStorage.setItem("bs.voiceSource", preferBrowser ? "browser" : "server"); } catch (e) {}
  stopAll();
  server = serverOk && !preferBrowser;
  setVoiceBtn();
}
setVoiceBtn();
// The same event picks the same wording on every screen: a hash of a seed (the fx id), not a dice roll.
function pick(lines, seed) {
  let h = 0; for (const ch of String(seed)) h = (h * 31 + ch.charCodeAt(0)) | 0;
  return lines[Math.abs(h) % lines.length];
}
// Speak one call-out (see "Who waits for whom" at the top).
function say(text) { enqueue("callout", "callout", text); }
const NUM = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"];
const num = n => NUM[n] || String(n);
// "the Orc", "the Barbarian", but "Sir Ragnar", "Verag" and a hero the players named ("Borin", issue #98)
// without "the". A monster whose name is a title (titled, from the quest file) keeps it: "the Witch Lord".
function who(w, f) { return w && (w.k === "a" || (w.name && !w.titled) || (w.k === "h" && heroName(w.id))) ? f.label : `the ${f.label}`; }
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
// The line for a combat result, when its dice have landed. stage: "attack" (hero attack), "mattack"
// (monster's attack roll), "defend" (the defender's roll that settles it).
function combatLine(stage, e, r, seed) {
  const A = who(e.a, fxWho(e.a)), D = who(e.d, fxWho(e.d));
  if ((stage === "attack" || stage === "mattack") && e.d20 != null) {
    if (!e.hit) return pick([`${cap(A)} attacks ${D}, and misses.`, `${cap(A)} swings at ${D}, but misses.`, `A miss!`], seed);
    const crit = e.crit ? "Critical hit! " : "";
    if (e.kill) return `${crit}${pick([`${cap(D)} is slain!`, `${cap(A)} destroys ${D}!`, `${cap(D)} falls!`], seed)}`;
    if (e.fell) return `${crit}${pick([`${cap(D)} has fallen!`, `${cap(D)} drops to zero HP!`], seed)}`;
    if (!e.dmg) return `${cap(D)} takes no damage.`;
    return `${crit}${cap(A)} hits ${D} for ${e.dmg} damage! ${cap(D)} has ${e.left} HP left.`;
  }
  if (stage === "attack") {
    if (!e.hits) return pick([`${cap(A)} misses.`, `A miss!`, `${cap(D)} is untouched.`], seed);
    if (!e.dmg) return pick([`${cap(D)} blocks the blow.`, `Blocked!`], seed);
    if (e.kill) return pick([`${cap(D)} is slain!`, `${cap(A)} destroys ${D}!`, `${cap(D)} falls!`], seed);
    return `${num(e.dmg)} ${e.dmg === 1 ? "wound" : "wounds"}! ${cap(D)} has ${num(e.left).toLowerCase()} Body left.`;
  }
  if (stage === "mattack") {
    const n = r;
    if (!n) return pick([`${cap(A)} attacks ${D}, and misses.`, `${cap(A)} swings at ${D}, but misses.`], seed);
    return `${cap(A)} attacks ${D}! ${num(n)} ${n === 1 ? "skull" : "skulls"}.`;
  }
  if (r.fell) return pick([`${cap(D)} has fallen!`, `${cap(D)} falls!`], seed);
  if (!r.dmg) return pick([`${cap(D)} blocks the blow.`, `${cap(D)} takes no damage.`], seed);
  return `${cap(D)} loses ${num(r.dmg).toLowerCase()} Body.`;
}

export { canRead, canSpeak, cap, checkSpeech, combatLine, narrationDone, NUM, num, pick, prefetch, reading, say, sentences, setVoice, setVoiceBtn, setVoiceSource, startReading, stopReading, storyVoice, voiceOn, voiceSources, who };
