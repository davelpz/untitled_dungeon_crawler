// board/keys.js: Shortcut keys for the action bar (Dave, 10 Dec 2026): Space rolls to move, Enter ends the turn,
// and a letter for each common action. Enter and Space also close a scroll (a search result, a quest note) or an
// enlarged card, as a click or Escape does; that comes first, so the key that closes a scroll never also acts.
//
// What it owns: which key goes with which action (KEYS), the small key mark on each button, and the one keydown
// handler. A key only clicks the action bar's own button (marked data-key by view.js), so it can do nothing the bar
// does not offer at that moment: a greyed-out button ignores its key, and the server still checks every action.
// What it does not own: the buttons (view.js renderSide builds them, in 2D and in the 3D HUD alike) or the 3D
// camera keys (Q, E, F, R, + and -, in view3d.js), which these keys keep clear of, like Escape (main.js).

const KEYS = {
  roll: { key: " ", show: "Space" },
  undo: { key: "u", show: "U" },
  attack: { key: "a", show: "A" },
  cast: { key: "c", show: "C" },
  treasure: { key: "t", show: "T" },
  traps: { key: "p", show: "P" },
  ask: { key: "z", show: "Z" },
  end: { key: "Enter", show: "Enter" },
};

// Mark a button with its key: data-key for the handler, a small badge, and the key in its tooltip.
function markKey(button, action) {
  const k = KEYS[action];
  if (!k) return;
  button.dataset.key = k.key;
  button.insertAdjacentHTML("beforeend", `<kbd class="hk" aria-hidden="true">${k.show}</kbd>`);
  button.title = `${button.title} (${k.show})`;
  button.setAttribute("aria-keyshortcuts", k.key === " " ? "Space" : k.show);
}

// Not while typing, while a pop-up, a scroll, a card or the title screen is up, or with Ctrl / Alt / Cmd held
// (browser shortcuts). A key held down does not repeat: holding Enter must not end two turns.
function keysOff(e) {
  if (e.ctrlKey || e.altKey || e.metaKey || e.repeat) return true;
  if (e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable]")) return true;
  return !!document.querySelector(".modal-back:not([hidden]), #qnote:not([hidden]), #cardView:not([hidden]), #title:not([hidden])");
}

// The scroll or card on screen that a click closes, if any (board/cards.js closeNote / closeCard on its click).
function dismissable() {
  const note = document.getElementById("qnote"), card = document.getElementById("cardView");
  if (note && !note.hidden && note.classList.contains("open")) return note;
  if (card && !card.hidden) return card;
  return null;
}

document.addEventListener("keydown", e => {
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if ((key === "Enter" || key === " ") && !e.repeat && !e.ctrlKey && !e.altKey && !e.metaKey
      && !document.querySelector("#title:not([hidden])")) {
    const up = dismissable();
    if (up) { e.preventDefault(); up.click(); return; }
  }
  if (!Object.values(KEYS).some(k => k.key === key) || keysOff(e)) return;
  const button = [...document.querySelectorAll("#actions button[data-key]")].find(b => b.dataset.key === key);
  if (!button) return;                    // no such action now: the key does what it always did
  // Space and Enter would also press whichever button has the focus (the Menu button after a click, say): the
  // shortcut wins, so the key never does two things. A greyed-out action swallows its key and does nothing.
  e.preventDefault();
  if (!button.disabled) button.click();
});

export { KEYS, markKey };
