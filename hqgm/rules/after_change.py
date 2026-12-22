"""What runs after every change to game/state, whoever made it (issue #73).

The board's actions, Claude's checked tools, Claude resolving a request and Claude's raw write_doc all
call :func:`after_change` once, after their own rules and before the state is stored. Before #73 each path
ran a different subset of these, so a quest note could stay unplayed or a won quest go unnoticed depending
on who made the change.

What it owns: the order of the checks. What it does not own: the checks themselves (``traps.drop_behind``,
``events.check``, ``turns.settle``, ``ending.check``), or storing the result (hqgm.changes).

It sits at the top of the rules: no other rules module imports it.
"""

from __future__ import annotations

from typing import Any

from . import ending, events, fx_rev, traps, turns, zones
from .schema import GameState, Quest


def after_change(state: GameState, quest: Quest, fx: dict[str, Any]) -> list[dict[str, Any]]:
    """Bring ``state`` (mutated in place) up to date after a change, in this order:

    1. a self-dropping falling block that every hero has passed comes down (Quest 12, issue #40);
    2. quest notes whose ``when`` came true play (an event can move figures or reveal rooms, which the
       next two checks must see);
    3. the next round starts if Zargon is done and every defense is rolled;
    4. ``questOver`` is set or cleared (won, or every hero fallen).

    ``fx`` = {"id", "ts"} of the change, for any animation an event writes. Returns the events played.
    Between quests (the armory) nothing runs: there is no dungeon to check.
    """
    if state.get("phase") == "armory":
        return []
    zquest = zones.active_zone_quest(quest, state.get("zone"))
    traps.drop_behind(state, zquest, fx)
    played = events.check(state, zquest, fx, fx_rev(fx), int(fx["ts"]))
    turns.reset_out_of_combat(state, zquest)
    if state.get("phase") == "heroes":
        active = state.get("active")
        h = (state.get("heroes") or {}).get(active or "")
        if active and h and not h.get("alive", True) and not turns.has_death_save(state):
            turns.end_turn(state)
    turns.settle(state)
    ending.check(state, quest)
    return played
