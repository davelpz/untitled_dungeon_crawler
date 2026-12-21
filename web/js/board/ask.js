// board/ask.js: Ask Zargon (issue #105, step 3): the box where a hero's player types a question.
//
// The question goes out as a "request" action with its words; hqgm/rules/ask.py keeps it. When Zargon has a voice
// (S.options.zargonAnswers) the server brings his answer back by itself as a scroll (board/cards.js, kind "answer");
// otherwise the question waits for "go" in Claude, and the box says so. What it does not own: the open questions on
// the board (view.js renderSide) or the answer.
import { $, esc, HERO_META, S, send } from "./core.js";

const MOST = 300;                             // letters; hqgm/rules/ask.py QUESTION_CHARS refuses more
let draft = "";                               // kept when the box is closed without asking

function openAsk() {
  const here = S.options && S.options.zargonAnswers;
  $("askModalBody").innerHTML = `
    <div class="mhead"><div><h2 id="askTitle">Ask Malakor</h2>
      <div class="sub">${esc(HERO_META[S.active].label)} asks. It does not use your action. ${here ? "He answers on a scroll in a few seconds." : "The answer comes when you type go in Claude."}</div></div></div>
    <form class="mbody" id="askForm">
      <textarea id="askText" rows="3" maxlength="${MOST}" aria-labelledby="askTitle" placeholder="Can I attack diagonally with a staff?"></textarea>
      <div class="ask-btns"><button type="button" id="askCancel">Cancel</button><button type="submit" class="brass" id="askSend">Ask</button></div>
    </form>`;
  const text = /** @type {HTMLTextAreaElement} */ ($("askText")), ask = /** @type {HTMLButtonElement} */ ($("askSend"));
  text.value = draft;
  const mark = () => { draft = text.value; ask.disabled = !text.value.trim(); };
  mark();
  text.addEventListener("input", mark);
  // Enter asks, as in a chat; Shift+Enter makes a new line.
  text.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!ask.disabled) submit(); } });
  $("askForm").addEventListener("submit", e => { e.preventDefault(); submit(); });
  $("askCancel").addEventListener("click", closeAsk);
  $("askModal").hidden = false;
  text.focus();
}

async function submit() {
  const text = draft.trim();
  if (!text || !S.active) return;
  closeAsk();
  if (await send("request", { hero: S.active, kind: "other", text })) draft = "";      // refused: the words are kept
}

function closeAsk() { $("askModal").hidden = true; }
$("askModal").addEventListener("click", e => { if (e.target.id === "askModal") closeAsk(); });

export { closeAsk, openAsk };
