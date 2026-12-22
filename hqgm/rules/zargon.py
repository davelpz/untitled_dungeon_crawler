"""Malakor's turn execution (:func:`zargon_turn`, :func:`begin_turn`, :class:`TurnInPlay`) and GM facade.

* :func:`zargon_turn`: a whole GM turn in one call. Every move and attack is checked in order against
  the board as left by earlier monsters; if any is illegal, nothing is applied.
* :func:`begin_turn` and :class:`TurnInPlay`: the same turn one action at a time, used by the built-in
  tactics engine (:mod:`hqgm.rules.tactics`).
* Read-only GM views (:func:`situation`, :func:`monster_options`, :func:`next_step`, etc.) live in
  :mod:`hqgm.rules.zargon_views`, and manual rulings (:func:`narrate`, :func:`gm_adjust`,
  :func:`trigger_event`, :func:`place_monster`) live in :mod:`hqgm.rules.gm_adjust`; all are re-exported
  here so callers keep one import path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..board import cell_key, layout_for
from ..roster import monster_name
from . import Illegal, combat
from . import effects as fx_
from .allies import target as ally_target
from .figures import blocked_squares, mref, the
from .geometry import can_melee
from .gm_adjust import (
    ALLY_FIELDS,
    HERO_FIELDS,
    LEAST,
    MONSTER_FIELDS,
    REQUIRED_FIELDS,
    TOP_FIELDS,
    gm_adjust,
    narrate,
    place_monster,
    trigger_event,
)
from .movement import monster_move_speed, monster_reach, monster_route
from .options import death_saves
from .reveal import explored, speak
from .schema import GameState, Monster, Quest
from .spells import cast_dread_spell, log_before
from .turns import settle
from .zargon_views import (
    REQUEST_WORDS,
    board_notes,
    does_alone,
    monster_action_budget,
    monster_options,
    next_step,
    plays_alone,
    situation,
    skips,
    spells_left,
)

__all__ = [
    "ALLY_FIELDS",
    "HERO_FIELDS",
    "LEAST",
    "MONSTER_FIELDS",
    "REQUEST_WORDS",
    "REQUIRED_FIELDS",
    "TOP_FIELDS",
    "TurnInPlay",
    "begin_turn",
    "board_notes",
    "does_alone",
    "gm_adjust",
    "monster_action_budget",
    "monster_options",
    "narrate",
    "next_step",
    "place_monster",
    "plays_alone",
    "situation",
    "spells_left",
    "trigger_event",
    "zargon_turn",
]


def zargon_turn(state: GameState, quest: Quest, actions: list[dict[str, Any]],
                narration: str, fx: dict[str, Any], set_ids: list[str] | None = None) -> dict[str, Any]:
    """Run Malakor's whole turn. ``actions`` = [{"monster", "to"?: [x, y], "attack"?: hero}], in order."""
    _check_turn(state)
    if not isinstance(actions, list):
        raise Illegal('actions must be a list like [{"monster": "or2", "to": [8, 9], "attack": "elf"}].')
    turn = begin_turn(state, quest, fx, set_ids)
    for a in actions:
        turn.act(a)
    return turn.finish(narration)


def _check_turn(state: GameState) -> None:
    """Refuse a GM turn that is not due."""
    if state.get("phase") != "zargon":
        raise Illegal(f"It is not Malakor's turn (phase is {state.get('phase')!r}). Wait until the heroes end their turns.")
    if state.get("zargonDone"):
        raise Illegal("Malakor's turn is already done this round.")


def begin_turn(state: GameState, quest: Quest, fx: dict[str, Any], set_ids: list[str] | None = None) -> TurnInPlay:
    """Start Malakor's turn: sleeping monsters try to wake first, then call ``act`` per monster and ``finish``."""
    _check_turn(state)
    asleep = {mid for mid, m in (state.get("monsters") or {}).items() if not fx_.monster_wakes(state, m)}
    entries = state.get("log") or []
    mark = entries[-1] if entries else None
    return TurnInPlay(state, quest, fx, blocked_squares(state, quest), asleep, set_ids=set_ids, log_mark=mark)


@dataclass
class TurnInPlay:
    """GM's turn in progress (:func:`begin_turn`): enforces 2 Actions per monster (max 1 Attack) and
    resolves d20+d6 attacks immediately against passive Evasion and Armor."""

    state: GameState
    quest: Quest
    fx: dict[str, Any]
    blockers: set[str]
    asleep: set[str]
    seen: set[str] = field(default_factory=set)
    events: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    last_dice: dict[str, Any] | None = None
    set_ids: list[str] | None = None
    log_mark: dict[str, Any] | None = None

    def can_act(self, mid: str) -> bool:
        m = self.state["monsters"][mid]
        return mid not in self.asleep and monster_action_budget(self.state, m) > 0

    def act(self, a: Any) -> None:
        """One monster's turn (GDD section 3.2): up to 2 Actions (1 if staggered), max 1 Attack.
        Supports Move+Attack (``to`` + ``attack``), Attack+Move (``attack`` + ``afterTo``),
        Move+Move (``to`` up to 2*movement with no attack/cast), or Move+Cast."""
        state = self.state
        n = len(self.seen) + 1
        where = f"action {n}"
        mid = a.get("monster") if isinstance(a, dict) else None
        m = (state.get("monsters") or {}).get(str(mid))
        if not m or mid is None:
            on_board = ", ".join(state.get("monsters") or {}) or "none"
            raise Illegal(f"{where}: no monster {mid!r} on the board. On the board: {on_board}.")
        if mid in self.seen:
            raise Illegal(f"{where}: {mid} already acted this turn.")
        self.seen.add(mid)
        where = f"action {n} ({monster_name(m)} {mid})"
        to, after_to, target, spell = a.get("to"), a.get("afterTo"), a.get("attack"), a.get("cast")
        budget = monster_action_budget(state, m)
        _check_may_act(state, m, mid in self.asleep, to, after_to, target, spell, budget, where)

        speed = monster_move_speed(m)
        moving_before = to is not None and list(to) != [m["x"], m["y"]]
        moving_after = after_to is not None
        actions_used = (1 if (target or spell) else 0) + (1 if moving_after else 0)
        max_before = speed * 2 if (moving_before and actions_used == 0 and budget >= 2) else speed

        steps = self.move(mid, m, to, where, max_steps=max_before) if moving_before else 0
        move_actions = 0 if steps == 0 else (2 if steps > speed else 1)
        if move_actions + actions_used > budget:
            raise Illegal(f"{where}: only has {budget} Action{'s' if budget != 1 else ''} this turn.")

        res: dict[str, Any] = {"monster": mid, "to": [m["x"], m["y"]], "steps": steps}
        if m.get("statue") == "awake" and (steps or target or spell or moving_after):
            del m["statue"]
        if spell:
            res["cast"] = self.cast(mid, spell, where)
        if target:
            res.update(self.attack(mid, m, target, where))
        if moving_after and list(after_to) != [m["x"], m["y"]]:
            after_steps = self.move(mid, m, after_to, where, max_steps=speed)
            res["afterTo"] = [m["x"], m["y"]]
            res["steps"] = steps + after_steps
        self.results.append(res)

    def move(self, mid: str, m: Monster, to: Any, where: str, *, max_steps: int | None = None) -> int:
        """Move ``m`` to ``to`` within ``max_steps`` (default: 1 Move action). Returns squares moved."""
        state, quest = self.state, self.quest
        if not (isinstance(to, (list, tuple)) and len(to) == 2):
            raise Illegal(f'{where}: "to" must be [x, y].')
        limit = monster_move_speed(m) if max_steps is None else max_steps
        reach = monster_reach(state, quest, mid, self.blockers, max_steps=limit)
        k = cell_key(int(to[0]), int(to[1]))
        if k not in reach:
            raise Illegal(f"{where}: cannot reach {to[0]},{to[1]} within {limit} squares (walls, closed doors, "
                          f"furniture and figures block). Call monster_options('{mid}') for reachable squares.")
        route = monster_route(state, quest, mid, (int(to[0]), int(to[1])), self.blockers, max_steps=limit)
        known = explored(state)
        move_ev: dict[str, Any] = {"type": "move", "a": mref(m)}
        if route and (known is None or all(cell_key(x, y) in known for x, y in route)):
            move_ev["path"] = route
        m["x"], m["y"] = int(to[0]), int(to[1])
        move_ev["to"] = [m["x"], m["y"]]
        self.events.append(move_ev)
        return reach[k]

    def cast(self, mid: str, spell: Any, where: str) -> dict[str, Any]:
        if not isinstance(spell, dict) or not spell.get("spell"):
            raise Illegal(f'{where}: "cast" must be like {{"spell": "Fear", "target": "elf"}}.')
        out = cast_dread_spell(self.state, self.quest, mid, spell["spell"], spell.get("target"), self.fx,
                               direction=spell.get("direction"), adjacent_casters=int(spell.get("adjacent_casters") or 0),
                               item=spell.get("item"), in_turn=True, set_ids=self.set_ids)
        if out.get("needs_ruling"):
            raise Illegal(f"{where}: {out['needs_ruling']}")
        if out.get("questMonsters") is not None:
            raise Illegal(f"{where}: cast Escape with cast_spell, not inside zargon_turn.")
        ev = out.pop("fxEvent", None)
        if ev:
            self.events.append(ev)
        return out

    def attack(self, mid: str, m: Monster, target: str, where: str) -> dict[str, Any]:
        """``m`` attacks an adjacent hero or ally immediately (d20+d6 vs passive Evasion & Armor)."""
        state = self.state
        ally = ally_target(state, target)
        h = state["heroes"].get(target) or ally
        if not h:
            raise Illegal(f"{where}: no hero or ally {target!r}.")
        if not h.get("alive", True):
            raise Illegal(f"{where}: {h['name'] if ally else the(target, state)} has already fallen.")
        if not ally and (why := fx_.stone_block(state, target)):
            raise Illegal(f"{where}: {why} Attack someone else or leave the attack out.")
        if not can_melee(state.get("doors") or {}, m["x"], m["y"], h["x"], h["y"], layout=layout_for(self.quest)):
            raise Illegal(f"{where}: {h['name'] if ally else the(target, state)} at {h['x']},{h['y']} is not next to "
                          f"{m['x']},{m['y']} (or a wall or closed door is between them).")
        res, ev, _line = combat.resolve_monster_attack(state, mid, target, is_ally=bool(ally))
        self.events.append(ev)
        self.last_dice = {
            "label": f"{monster_name(m)} attacks",
            "d20": res["d20"], "accuracy": res["accuracy"], "hitTotal": res["hitTotal"],
            "evasion": res["evasion"], "crit": res["crit"], "hit": res["hit"],
            "d6": res["d6"], "dmg": res["damage"],
        }
        return res

    def finish(self, narration: str) -> dict[str, Any]:
        """Finish the GM turn: clear 1-turn monster debuffs, log narration, and advance to the next round."""
        state, fx = self.state, self.fx
        for m in (state.get("monsters") or {}).values():
            if skips(state, m):
                del m["skipRound"]
            m.pop("actionsPenalty", None)
            m.pop("movePenalty", None)
        if narration:
            log_before(state, self.log_mark, narration, True)
            speak(state, narration, fx["id"], fx["ts"])
        if self.events:
            state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": self.events}
        if self.last_dice is not None:
            state["dice"] = self.last_dice
        state["zargonDone"] = True
        next_round = False if death_saves(state) else settle(state)
        return {"results": self.results, "defensesWaiting": [], "nextRoundStarted": next_round}


def _check_may_act(
    state: GameState,
    m: Monster,
    asleep: bool,
    to: Any,
    after_to: Any,
    target: Any,
    spell: Any,
    budget: int,
    where: str,
) -> None:
    """Validate monster action legality: max 1 Attack, no Attack+Cast, obey stagger/sleep/statue."""
    moves = bool(to and list(to) != [m["x"], m["y"]]) or bool(after_to)
    if target and spell:
        raise Illegal(f"{where}: a monster attacks or casts a spell, not both.")
    if after_to and not (target or spell):
        raise Illegal(f"{where}: afterTo is only used after an attack or spell (use to for Move + Move).")
    if budget <= 0 and (moves or target or spell):
        raise Illegal(f"{where}: has no Actions left this turn (asleep, statue, or skips turn).")
    if asleep and (moves or target):
        raise Illegal(f"{where}: it is asleep and cannot move or attack; leave it out.")
    if m.get("statue") == "asleep" and (moves or target or spell):
        raise Illegal(f"{where}: it is still a stone statue and cannot act until the quest wakes it; leave it out.")
    if target and m.get("castRound") == state.get("round"):
        raise Illegal(f"{where}: it cast a Dread spell this turn instead of attacking (it may still move).")
    if budget == 1 and moves and (target or spell):
        raise Illegal(f"{where}: is staggered and only has 1 Action this turn (may Move or Attack, not both).")
