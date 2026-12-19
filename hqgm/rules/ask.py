"""Ask Zargon: a hero's question, and the answer as a scroll (issue #105, step 3).

A question is an open request of kind "other" (``game/state.requests``) with the player's words in ``text``. Claude
answers it: by himself when the campaign gave Zargon a voice (hqgm.zargon_voice), otherwise in the Claude app after
"go" (resolve_request). Both ways end in :func:`answer`, so the table sees and hears the same thing.

What it owns: what a question may look like, when the server answers it by itself, and what an answer does to
game/state. What it does not own: who may ask and when (``intents.request``), what Claude is told
(``brief.question_brief``), or the request to Claude (hqgm.mind).

An answer is words only: it never moves a figure or changes a number. It sits low in the rules (above ``figures`` and
``reveal`` only), because ``intents``, ``search`` and ``zargon`` all use it.
"""

from __future__ import annotations

from typing import Any

from . import Illegal
from .figures import The, label, the
from .reveal import log, speak
from .schema import GameState

QUESTION_CHARS = 300


def answers_questions(state: GameState) -> bool:
    """Does the server get questions answered by itself? Only when Zargon plays by himself and has a voice."""
    return bool(state.get("autoZargon") and state.get("zargonVoice"))


def waiting_question(state: GameState) -> dict[str, Any] | None:
    """The first open question the server should have answered, or None. One that got no answer (``unanswered``)
    is left for "go", so a Claude that cannot be reached is not asked for ever."""
    if not answers_questions(state):
        return None
    return next((r for r in state.get("requests") or []
                 if r["kind"] == "other" and r.get("text") and not r.get("unanswered")), None)


def question(text: Any) -> str:
    """The player's words on one line, or Illegal when there are too many. Empty is allowed: the old way, where the
    question itself is typed in Claude."""
    words = " ".join(text.split()) if isinstance(text, str) else ""
    if len(words) > QUESTION_CHARS:
        raise Illegal(f"Keep the question under {QUESTION_CHARS} letters.")
    return words


def put(state: GameState, hid: str, text: str) -> None:
    """Open the question and say so in the log. A hero has one open question: a new one takes the place of theirs."""
    h = state["heroes"][hid]
    r: dict[str, Any] = {"hero": hid, "kind": "other", "round": state.get("round"), "x": h["x"], "y": h["y"]}
    if text:
        r["text"] = text
    state["requests"] = [q for q in state.get("requests") or [] if not (q["kind"] == "other" and q["hero"] == hid)] + [r]
    log(state, f'{label(hid, state)} asks Malakor: "{text}"' if text else f"{label(hid, state)} asks Malakor something.")
    if not (text and answers_questions(state)):
        state["log"][-1]["m"] += " Type go in Claude."


def answer(state: GameState, request: dict[str, Any], text: str, rev: int, now: int) -> None:
    """Zargon's answer to ``request``: a log line, his voice, and a scroll with the question above it. The caller
    has taken the request off the list."""
    log(state, text, True)
    speak(state, text, f"z{rev}", now)
    state["note"] = {"id": f"n{rev}", "kind": "answer", "eyebrow": f"{The(request['hero'], state)} asks Malakor",
                     "title": request.get("text") or "", "text": text, "gold": 0, "hero": request["hero"], "ts": now}


def no_answer(state: GameState, request: dict[str, Any]) -> None:
    """Claude could not answer ``request`` (one of ``state``'s): it stays open for "go"."""
    request["unanswered"] = True
    log(state, f"Malakor gives no answer to {the(request['hero'], state)}. Ask again, or type go in Claude.", True)
