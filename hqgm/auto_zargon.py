"""Zargon plays by himself: the server does his part the moment it is due (issue #105).

Until now Zargon's turn waited for a player to type "go" in Claude. With the campaign's setting "Zargon plays by
himself" on (game/state ``autoZargon``, the ``auto_zargon`` action), this store listener sees that the turn is due
(hqgm.rules.zargon.does_alone), waits a moment so the table sees whose turn it is, and plays it with the built-in
tactics (hqgm.rules.tactics), as one change like any other (hqgm.changes). If the campaign also has a voice for him
(``zargonVoice``), Claude's line, grudge and spell wish go into the turn when they come in time (hqgm.zargon_voice).

It does two more things the same way (step 3). It ends a quest that is won or lost, when the players press "End the
quest" or when nothing is left to do or decide (hqgm.rules.ending.ends_alone), with Mentor's epilogue and Zargon's
parting line from Claude if there is a voice. And it puts Claude's answer to a player's question on the board (hqgm.rules.ask).

What it owns: when each is done, one at a time, and what happens if it cannot be: the setting turns itself off and the
board asks for "go" again, so the game is never stuck. What it does not own: the tactics, the rules, the setting, or
what Claude is asked.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any, cast

from . import sets
from .changes import Draft, change, quest_path
from .gm_tools import close_quest
from .rules import ask, zones
from .rules.brief import Answer
from .rules.reveal import log as log_line
from .rules.schema import GameState
from .rules.tactics import play_turn
from .rules.zargon import does_alone, narrate
from .store import Doc, DocStore, VersionConflict
from .zargon_voice import ZargonVoice

log = logging.getLogger("hqgm.auto_zargon")

# Seconds between the last hero's turn and the monsters': long enough to read "Zargon's turn" on the board and for
# the hero's last step to finish.
PAUSE = 1.5
END_PAUSE = 6.0     # before a quest ends by itself: the last fight plays out and the table reads that it is won or lost
TRIES = 3           # a player's change that lands in the same instant makes ours out of date: look again


class _NotNow(Exception):
    """The turn stopped being due while we waited (someone played it, or turned the setting off)."""


async def _silence() -> Answer:
    """The last words of a Zargon without a voice."""
    return Answer()


# What the log says when the server could not do its part and hands it back to "go".
GAVE_UP = {"zargon_turn": "play his turn", "end_quest": "end the quest", "answer": "answer"}


class AutoZargon:
    """Store listener that does Zargon's part when it is due and the open campaign says so."""

    def __init__(self, store: DocStore, pause: float | None = None, voice: ZargonVoice | None = None):
        self.store = store
        self.voice = voice                       # None: he plays in silence
        self.pause = PAUSE if pause is None else pause
        self.end_pause = END_PAUSE if pause is None else pause
        self._task: asyncio.Task[None] | None = None

    async def __call__(self, path: str, doc: Doc | None) -> None:
        if path == "game/state":
            if self.voice and doc:
                self.voice.heard(doc)
            self.check()

    def check(self) -> None:
        """Start if something is due and nobody is at it. Never waits: the store calls this in the middle of a write,
        and what is due is a write of its own."""
        if self.due() and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._run())

    def due(self) -> str | None:
        """What is due: "zargon_turn", "end_quest", "answer" or None (hqgm.rules.zargon.does_alone)."""
        doc = self.store.get("game/state")
        return does_alone(cast(GameState, doc.data)) if doc else None

    async def stop(self) -> None:
        """Server shutdown: drop a turn still waiting to start."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self.voice:
            await self.voice.stop()

    async def _run(self) -> None:
        """Go on for as long as something is due. A loop, because a turn that comes due while this task is still
        finishing (a round every hero sleeps through) finds it running and starts no second one."""
        failed = 0
        do = {"zargon_turn": self._turn, "end_quest": self._end, "answer": self._answer}
        while what := self.due():
            try:
                await do[what]()
                failed = 0
            except _NotNow:
                continue
            except VersionConflict as e:          # another change, or another campaign opened (SaveSwitched)
                failed += 1
                log.info("Malakor's part (%s) met another change (%s)", what, e)
                if failed >= TRIES:
                    await self._give_up(what)
                    return
            except Exception:
                log.exception("Malakor could not do his part by himself (%s)", what)
                await self._give_up(what)
                return

    # ----- the monsters' turn -----

    async def _turn(self) -> None:
        if self.voice:
            self.voice.prepare()                     # he thinks while the table reads "Zargon's turn"
        await asyncio.sleep(self.pause)
        await self._play(await self.voice.answer() if self.voice else None)

    async def _play(self, answer: Answer | None) -> None:
        said = answer or Answer(grudge=self.voice.grudge() if self.voice else None)

        def run(d: Draft) -> dict[str, Any]:
            if does_alone(d.state) != "zargon_turn":          # checked again on the state this change really starts from
                raise _NotNow
            zquest = zones.active_zone_quest(d.quest, d.state.get("zone"))
            out = play_turn(d.state, zquest, d.fx, said.grudge, said.line, said.wish, sets.enabled(d.read("campaign")))
            moved = out.pop("questMonsters", None)
            if moved is not None:                 # Escape: the caster is back in the private quest map
                d.write(quest_path(d.quest["id"]), {"monsters": moved})
            return out
        _, result, _ = await change(self.store, "zargon", run)
        log.info("Malakor played his turn: %s", result["results"] or "no monster acted")

    # ----- the end of a quest -----

    async def _end(self) -> None:
        """Close the quest with the epilogue. It cannot be undone, so everything is looked at again at the moment it
        is stored: a hero may have stepped off the stairs, or another campaign may be open."""
        generation, doc = self.store.generation, self.store.get("game/state")
        pressed = doc is not None and doc.data.get("ending") is not None
        words, _ = await asyncio.gather(self.voice.ending() if self.voice else _silence(),
                                        asyncio.sleep(0 if pressed else self.end_pause))
        if self.store.generation != generation:
            raise _NotNow

        def run(d: Draft) -> dict[str, Any]:
            if does_alone(d.state) != "end_quest":
                raise _NotNow
            give = (d.state.get("ending") or {}).get("give")
            summary = close_quest(d, d.state["questOver"]["outcome"], give=give, epilogue=words.epilogue)
            if words.line:                    # the board says it after the scroll has been read (board/voice.js)
                narrate(d.state, words.line, d.rev, d.fx["ts"], {})
            return summary
        _, summary, _ = await change(self.store, "zargon", run)
        log.info("quest %s ended: %s", summary["quest"], summary["outcome"])

    # ----- a question -----

    async def _answer(self) -> None:
        """Have the first open question answered, or leave it for "go" and say so."""
        generation, doc = self.store.generation, self.store.get("game/state")
        asked = ask.waiting_question(cast(GameState, doc.data)) if doc else None
        if asked is None:
            raise _NotNow
        words = await self.voice.reply_to(asked) if self.voice else ""

        def run(d: Draft) -> None:
            # The same question, still open? Claude may have answered it in the app, or the hero asked another.
            mine = ask.waiting_question(d.state)
            if self.store.generation != generation or mine is None or mine != asked:
                raise _NotNow
            if words:
                d.state["requests"] = [r for r in d.state["requests"] if r is not mine]
                ask.answer(d.state, mine, words, d.rev, d.fx["ts"])
            else:
                ask.no_answer(d.state, mine)
        for left in reversed(range(TRIES)):      # the answer is paid for: a player's step in between does not lose it
            try:
                await change(self.store, "zargon", run)
                return
            except VersionConflict:
                if not left:
                    raise

    # ----- when it cannot be done -----

    async def _give_up(self, what: str) -> None:
        """Back to "type go in Claude" for this campaign, with a line in the log so the table knows why."""
        def run(d: Draft) -> None:
            if does_alone(d.state) != what:
                raise _NotNow
            d.state["autoZargon"] = False
            d.state.pop("ending", None)
            log_line(d.state, f"Malakor could not {GAVE_UP[what]} by himself. Type go in Claude. (The Settings screen "
                              "turns him on again.)", True)
        try:
            await change(self.store, "zargon", run)
        except _NotNow:
            pass
        except Exception:
            log.exception("could not turn Malakor's own turns off")
