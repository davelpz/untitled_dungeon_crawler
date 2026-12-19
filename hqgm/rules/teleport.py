"""Teleporting doors (Quest 10, Castle of Mystery): every door of the quest sends the hero who goes through it to a
numbered square picked by 2 red dice.

The quest file's ``teleport`` maps each dice total, "2" to "12", to a square ([x, y]); 2 and 12 share one, by the
stairway. Its board gets ``teleport: true`` (hqgm.rules.intents.public_board), so the board offers the door without
seeing the map. The Quest Book's note, with Dave's rulings of 11 Dec 2026:

* A hero standing next to an open door, with at least one square of movement left, goes "through the door": the
  move stops at once and 2 red dice pick the square. A roll of the square the hero stands on (the number beside the
  door being used) is rolled again (Dave), as the note says for a figure landed on.
* Landing on a hero or a monster: that figure loses 1 Body and, if still alive, rolls 2 red dice to teleport in
  turn (again rolling anew for its own square), which can land on another figure. The first hero stays where they
  landed.
* One door per turn: the move ends at the door, and ``turn.teleported`` refuses a second.
* Only heroes use the doors (Dave): beyond each door is solid rock, which keeps monsters in their rooms.

What it owns: the door check (:func:`through_door_refusal`, also used by hqgm.rules.options) and the teleport with its
chain of landings (:func:`through_door`). What it does not own: opening doors (hqgm.rules.intents), damage and
falling (hqgm.rules.effects) and what a hero sees on landing (hqgm.rules.reveal).
"""

from __future__ import annotations

from typing import Any, cast

from .. import dice
from ..board import door_cells
from ..roster import monster_name
from . import Illegal
from . import effects as fx_
from .figures import The, hero_at, label
from .reveal import log, reveal_from
from .schema import GameState, Quest

CHAIN_MAX = 12          # landings in one teleport before the dice are trusted no further (scripted dice in tests)


def through_door_refusal(state: GameState, hid: str) -> tuple[str | None, str | None]:
    """(door key, None) when hero ``hid`` may go through a door now, else (None, why). The door is an open one of
    the quest next to the hero's square; it is the hero's turn and they have movement left and no door yet."""
    if not (state.get("board") or {}).get("teleport"):
        return None, "The doors of this quest are ordinary doors."
    turn = state.get("turn") or {}
    if state.get("phase") != "heroes" or state.get("active") != hid or turn.get("hero") != hid:
        return None, "It is not this hero's turn."
    if turn.get("teleported"):
        return None, "Heroes may only pass through one door per turn."
    # doorStep: a turn saved before 12 Dec 2026, when a hero who acted first lost the rest of the move at a door.
    if (turn.get("moveLeft") or 0) <= 0 and not turn.get("doorStep"):
        return None, "Going through a door is a step: roll to move first (and have a square of movement left)."
    key = open_door_beside(state, hid)
    if key:
        return key, None
    return None, "Stand next to an open door to go through it."


def open_door_beside(state: GameState, hid: str) -> str | None:
    """The key of an open door with hero ``hid`` on either side of it, or None."""
    h = state["heroes"][hid]
    for key, st in (state.get("doors") or {}).items():
        if st != "open":
            continue
        d, x, y = key.split(":")
        ax, ay, bx, by = door_cells(d, int(x), int(y))
        if (h["x"], h["y"]) in ((ax, ay), (bx, by)):
            return key
    return None


def _roll_square(state: GameState, quest: Quest, here: tuple[int, int]) -> tuple[list[int], tuple[int, int]]:
    """2 red dice and the square they pick; a roll of ``here`` is rolled again (a few times at most)."""
    squares = quest.get("teleport") or {}
    for _ in range(CHAIN_MAX):
        reds = dice.roll_red(2)
        p = squares.get(str(sum(reds)))
        if not p:
            raise Illegal(f"Quest {quest.get('id')} has no teleport square for a roll of {sum(reds)}.")
        if (int(p[0]), int(p[1])) != here:
            return reds, (int(p[0]), int(p[1]))
    raise Illegal("The dice kept rolling the same square.")


def _monster_at(state: GameState, x: int, y: int) -> str | None:
    return next((mid for mid, m in (state.get("monsters") or {}).items() if (m["x"], m["y"]) == (x, y)), None)


def through_door(state: GameState, quest: Quest, hero: str) -> dict[str, Any]:
    """Hero ``hero`` goes through the door next to them and teleports. Returns {"door", "rolls": [...]}: one entry
    per figure moved, in order ({"who", "kind", "roll", "to"}), and the monsters revealed on the way."""
    key, why = through_door_refusal(state, hero)
    if not key:
        raise Illegal(why or "No door to go through.")
    turn = state["turn"]
    turn["teleported"] = True
    turn["moved"] = True
    turn["moveLeft"] = 0                                     # the move stops at the door
    turn.pop("doorStep", None)
    turn["noUndo"] = True                                    # the dice have spoken: no taking the move back
    rolls: list[dict[str, Any]] = []
    revealed: list[Any] = []
    first = True
    kind, who = "h", hero
    for _ in range(CHAIN_MAX):
        fig = cast(dict[str, Any], state["heroes"][who] if kind == "h" else state["monsters"][who])
        reds, (x, y) = _roll_square(state, quest, (fig["x"], fig["y"]))
        name = label(who, state) if kind == "h" else monster_name(state["monsters"][who])
        victim_h = hero_at(state, x, y, except_hero=who if kind == "h" else None)
        victim_m = _monster_at(state, x, y)
        fig["x"], fig["y"] = x, y
        rolls.append({"who": who, "kind": kind, "roll": sum(reds), "to": [x, y]})
        state["dice"] = {"label": f"{name} teleports", "red": reds}
        roll_txt = dice.format_roll(reds)
        log(state, (f"{The(hero, state)} steps through the door and is teleported: rolls {roll_txt}." if first
                    else f"{name} is teleported: rolls {roll_txt}."))
        if kind == "h":
            revealed += reveal_from(state, quest, x, y)
        first = False
        # Who was landed on loses 1 Body and, if still standing, teleports in turn.
        if victim_h:
            fx_.damage_hero(state, victim_h, 1, f"Landed on by {name}")
            if not state["heroes"][victim_h].get("alive"):
                break
            kind, who = "h", victim_h
        elif victim_m:
            fx_.damage_monster(state, victim_m, 1, f"Landed on by {name}", by=hero)
            if victim_m not in (state.get("monsters") or {}):
                break
            kind, who = "m", victim_m
        else:
            break
    return {"door": key, "rolls": rolls, "revealed": revealed}
