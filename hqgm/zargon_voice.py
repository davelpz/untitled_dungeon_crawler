"""Zargon speaks: when Claude is asked for his words, how long the table waits, and where the answer goes (issue #105,
steps 2 and 3).

On his turn (hqgm.auto_zargon) Claude is asked once, while the board shows that the monsters stir. An answer in time
gives the turn its spoken line, its grudge and a wish for a Dread spell. A late one never holds the game up: the
monsters play with the built-in tactics and the line is said when it comes. Between his turns he gets one extra line a
round at most, when a hero falls or a named monster dies. That makes two requests a round the most it can cost, plus
one for each question a player asks (:meth:`ZargonVoice.reply_to`) and one when a quest ends (Mentor's
epilogue and Zargon's parting line).

What it owns: the timing, his notebook ``zargon/memory`` (read, updated, with what the campaign has cost so far), and
what happens without an answer: a silent turn, and one line in the game log until he speaks again.
What it does not own: what he is told and which parts of his answer count (hqgm.rules.brief), the request
(hqgm.mind), his character and tasks (data/zargon_*.md) or the turn itself (hqgm.auto_zargon).

Nothing here raises into the game: whatever goes wrong, the turn is played.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any, TypeVar, cast

from .changes import Draft, change, ensure_quest, quest_number
from .mind import MODELS, Mind, MindError, Reply
from .rules.brief import (
    ENDING_SCHEMA,
    QUESTION_SCHEMA,
    SCHEMA,
    Answer,
    big_news,
    brief,
    check_answer,
    check_ending,
    check_question,
    ending_brief,
    question_brief,
    remember,
)
from .rules.reveal import log as log_line
from .rules.schema import GameState, Quest, ZargonMemory
from .rules.zargon import narrate, plays_alone
from .store import Doc, DocStore, VersionConflict, Write

log = logging.getLogger("hqgm.zargon_voice")

T = TypeVar("T")

MEMORY = "zargon/memory"
TEXTS = Path(__file__).resolve().parent.parent / "data"

LIMIT = 10.0        # seconds the monsters wait for his words, counted from the end of the last hero's turn
ENDING_LIMIT = 15.0     # seconds the end of a quest waits for the epilogue; then the scroll has the plain words
QUESTION_LIMIT = 25.0   # seconds a question may take; the monsters' turn waits for the answer too
TRIES = 3           # a line meets another change: say it again on the newer state

Moment = tuple[int, int, int]        # the open save (DocStore.generation), the quest and the round


def task_text(*names: str) -> str:
    """Who he is, then what is asked of him: data/zargon_character.md and zargon_<name>.md for each name. Read each
    time, so they can be edited while the server runs."""
    return "\n\n".join((TEXTS / f"zargon_{n}.md").read_text(encoding="utf-8").strip() for n in ("character", *names))


class ZargonVoice:
    def __init__(self, store: DocStore, mind: Mind, limit: float | None = None):
        self.store = store
        self.mind = mind
        self.limit = LIMIT if limit is None else limit
        self._tasks: set[asyncio.Task[Any]] = set()          # kept so none is garbage collected half way
        self._turn: tuple[Moment, float, asyncio.Task[Answer | None]] | None = None
        self._seen: tuple[int, GameState] | None = None      # the last game/state heard of, for big_news
        self._reacted: Moment | None = None                  # the last moment he got his extra line in
        self._complained = False                             # the table knows he cannot be reached

    # ----- his turn -----

    def prepare(self) -> None:
        """Ask for the turn that is due. Safe to call again for the same turn: it is asked for once."""
        moment, state = self._moment(), self._state()
        if moment is None or state is None or not self._wanted(state):
            self._turn = None
            return
        if self._turn is not None:
            if self._turn[0] == moment:
                return
            self._turn[2].cancel()                           # still no answer to an earlier turn: too late now
        self._turn = (moment, time.monotonic(), self._start(self._ask(state, "")))

    async def answer(self) -> Answer | None:
        """His answer for the turn :meth:`prepare` asked for, or None if there is none in time. A late answer is
        still said aloud when it comes."""
        if self._turn is None:
            return None
        turn = self._turn
        moment, since, task = turn
        try:
            await asyncio.wait({task}, timeout=max(0.0, self.limit - (time.monotonic() - since)))
            if task.done():
                return None if task.cancelled() else task.result()
            log.info("no words in %.0f s: the monsters move without them", self.limit)
            self._start(self._say_when_ready(moment, task))
            return None
        finally:
            if self._turn is turn:
                self._turn = None

    def grudge(self) -> str | None:
        """The hero he wanted hurt most last time, for a turn his answer missed."""
        state = self._state()
        return self._memory().get("grudge") if state and state.get("zargonVoice") else None

    # ----- between his turns -----

    def heard(self, doc: Doc) -> None:
        """A new game/state: is there something he cannot let pass? Never waits (the store calls this while it
        writes)."""
        state = cast(GameState, doc.data)
        before, self._seen = self._seen, (self.store.generation, state)
        if before is None or before[0] != self.store.generation or before[1].get("quest") != state.get("quest"):
            return
        news = big_news(before[1], state)
        moment = self._moment()
        # On his own turn the report tells it, and he never interrupts himself.
        busy = self._turn is not None and not self._turn[2].done()
        if not news or moment is None or moment == self._reacted or busy or plays_alone(state) or not self._wanted(state):
            return
        if state.get("questOver"):                           # the epilogue tells it
            return
        self._reacted = moment
        self._start(self._say_when_ready(moment, self._start(self._ask(state, news))))

    # ----- when a quest ends, and when a player asks -----

    async def ending(self) -> Answer:
        """Mentor's ``epilogue`` and Zargon's parting ``line`` for the quest that is over. Both are empty without a
        voice or an answer in time: the scroll then has the plain words and Zargon keeps quiet."""
        state = self._state()
        if state is None or not self._wanted(state):
            return Answer()
        answer = await self._in_time(ENDING_LIMIT, self._request(
            state, task_text("ending"), ending_brief, ENDING_SCHEMA, lambda now, raw, memory: check_ending(raw, memory)))
        return answer or Answer()

    async def reply_to(self, request: dict[str, Any]) -> str:
        """His answer to a player's question (one of game/state.requests), or "" if there is none."""
        state = self._state()
        if state is None or not self._wanted(state):
            return ""
        answer = await self._in_time(QUESTION_LIMIT, self._request(
            state, task_text("question", "rules"), lambda s, quest, memory: question_brief(s, quest, request),
            QUESTION_SCHEMA, lambda now, raw, memory: check_question(raw)))
        return answer or ""

    @staticmethod
    async def _in_time(limit: float, work: Coroutine[Any, Any, T | None]) -> T | None:
        try:
            return await asyncio.wait_for(work, limit)
        except TimeoutError:
            log.info("no answer in %.0f s", limit)
            return None

    # ----- for the Settings screen -----

    def status(self) -> dict[str, Any]:
        """Whether he can speak, who can speak for him, and what it has cost this campaign. Nothing secret."""
        why = self.mind.unavailable_reason()
        memory = self._memory()
        return {"ok": why is None, "why": why, "models": [{"key": k, "label": m.label} for k, m in MODELS.items()],
                "calls": memory.get("calls") or 0, "cost": round(memory.get("cost") or 0.0, 4)}

    async def stop(self) -> None:
        """Server shutdown: drop every request under way."""
        for t in list(self._tasks):
            t.cancel()
        for t in list(self._tasks):
            with contextlib.suppress(asyncio.CancelledError):
                await t

    # ----- inside -----

    def _start(self, work: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _state(self) -> GameState | None:
        doc = self.store.get("game/state")
        return cast(GameState, doc.data) if doc else None

    def _memory(self) -> ZargonMemory:
        return cast(ZargonMemory, self.store.get_copy(MEMORY) or {})

    def _moment(self) -> Moment | None:
        state = self._state()
        return (self.store.generation, quest_number(dict(state)), int(state.get("round") or 0)) if state else None

    @staticmethod
    def _wanted(state: GameState) -> bool:
        return bool(state.get("autoZargon")) and state.get("zargonVoice") in MODELS

    async def _ask(self, state: GameState, news: str) -> Answer | None:
        """His words for a turn, or about ``news``."""
        return await self._request(state, task_text("turn"), lambda s, quest, memory: brief(s, quest, memory, news), SCHEMA,
                                   check_answer)

    async def _request(self, state: GameState, system: str, report: Callable[[GameState, Quest, ZargonMemory], str],
                       schema: dict[str, Any], check: Callable[[GameState, Any, ZargonMemory], T]) -> T | None:
        """One request, its answer checked and noted down. None, never an error, when there is no answer."""
        generation = self.store.generation
        try:
            quest = await ensure_quest(self.store, quest_number(dict(state)), generation=generation)
            memory = self._memory()
            reply = await self.mind.ask(str(state.get("zargonVoice")), system, report(state, quest, memory), schema)
            now = self._state()
            if now is None or self.store.generation != generation:
                return None
            answer = check(now, reply.data, memory)
            await self._note_down(answer, reply, generation)
            self._complained = False
            return answer
        except MindError as e:
            await self._complain(str(e), generation)
        except VersionConflict as e:                         # another campaign was opened meanwhile (SaveSwitched)
            log.info("his words came too late: %s", e)
        except Exception:
            log.exception("Malakor could not find his words")
            await self._complain("something went wrong on the server", generation)
        return None

    async def _note_down(self, answer: Any, reply: Reply, generation: int) -> None:
        # Read again: another answer may have been noted while this one was on its way. Nothing is awaited between
        # this read and the write.
        # An answer to a question leaves nothing but its price.
        memory = remember(self._memory(), answer) if isinstance(answer, Answer) else self._memory()
        memory["calls"] = (memory.get("calls") or 0) + 1
        memory["cost"] = (memory.get("cost") or 0.0) + reply.cost
        await self.store.transaction([Write(MEMORY, memory, "set")], generation=generation)

    async def _say_when_ready(self, moment: Moment, asked: asyncio.Task[Answer | None]) -> None:
        """Say the line of an answer that did not come with a turn, unless the game has moved on too far for it."""
        answer = await asked
        if answer is None or not answer.line:
            return
        for _ in range(TRIES):
            now, state = self._moment(), self._state()
            if now is None or state is None or now[:2] != moment[:2] or now[2] > moment[2] + 1 or not self._wanted(state):
                return

            def run(d: Draft) -> None:
                narrate(d.state, answer.line, d.rev, d.fx["ts"], {})
            try:
                await change(self.store, "zargon", run)
                return
            except VersionConflict:
                continue
            except Exception:
                log.exception("could not say Malakor's line")
                return

    async def _complain(self, reason: str, generation: int) -> None:
        """Tell the table once why he is silent; not again until he has spoken."""
        if self._complained or self.store.generation != generation:
            return
        self._complained = True

        def run(d: Draft) -> None:
            log_line(d.state, f"Malakor is silent: {reason.rstrip('.')}. His monsters play on.", True)
        try:
            await change(self.store, "zargon", run)
        except Exception as e:
            self._complained = False
            log.info("could not tell the table why Malakor is silent: %s", e)
