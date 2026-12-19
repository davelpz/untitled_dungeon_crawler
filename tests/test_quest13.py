"""Quest 13, Quest for the Spirit Blade: falling-block squares are loose ceiling for the whole quest (1 red die on
stepping onto one: 4 to 6 costs 1 Body, only a 6 with a helmet; nothing falls, nothing blocks; issue #40), and the
Spirit Blade, a weapon found by a search, carried home wins."""

from __future__ import annotations

import json
from pathlib import Path

from rigs import FX

from hqgm.actions import apply_action
from hqgm.quests import validate
from hqgm.rules import ending, traps
from hqgm.rules.figures import rubble
from hqgm.rules.intents import new_game

Q13 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest13.json")
                 .read_text(encoding="utf-8"))


def walking(hero: str = "barbarian", x: int = 9, y: int = 10, moves: int = 6, **kit) -> dict:
    """Quest 13 with ``hero`` on (x, y) in the corridor west of the stairway room, the loose square 9,11 just
    south of him; it is his turn with ``moves`` squares to go."""
    s = new_game(Q13)
    s["active"] = hero
    s["turn"].update(hero=hero, moveRoll=moves, moveLeft=moves, moved=False)
    s["heroes"][hero].update(x=x, y=y, **kit)
    return s


def test_quest_13_is_valid():
    assert validate(Q13) == []
    assert Q13["fallingBlocks"] == "hurt" and Q13["win"] == {"carried": "Spirit Blade"}
    assert sorted((t["x"], t["y"]) for t in Q13["traps"] if t["kind"] == "block") == \
        [(0, 9), (9, 11), (12, 14), (13, 16), (19, 9), (19, 17)]
    assert Q13["notes"]["A"]["items"] == ["Spirit Blade"] and Q13["notes"]["B"]["gold"] == 200


def test_a_4_on_the_red_die_costs_1_body_and_the_hero_walks_on(rig):
    s = walking()
    hp = s["heroes"]["barbarian"]["hp"]
    rig(reds=(4,))
    apply_action(s, Q13, "step", {"to": [9, 11]}, FX)
    b = s["heroes"]["barbarian"]
    assert b["hp"] == hp - 1 and (b["x"], b["y"]) == (9, 11)
    assert s["active"] == "barbarian" and s["turn"]["moveLeft"] == 5      # the move goes on
    assert s["note"]["title"] == "Falling rubble!" and "rolls a 4 on the red die" in s["note"]["text"]
    assert (s.get("dice") or {}).get("label") != "Loose ceiling"          # the movement tray keeps the move
    assert s["looseCeiling"] == ["9,11"]                                    # known now: the board marks it
    assert "9,11" not in rubble(s) and "9,11" not in (s.get("traps") or {})   # nothing falls, no tile
    apply_action(s, Q13, "step", {"to": [9, 12]}, FX)                         # and it never blocks


def test_a_3_does_nothing_and_every_step_onto_it_rolls_again(rig):
    s = walking()
    hp = s["heroes"]["barbarian"]["hp"]
    rig(reds=(3, 5))
    apply_action(s, Q13, "step", {"to": [9, 11]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp
    assert s["note"]["title"] == "Loose ceiling" and "rolls a 3" in s["note"]["text"]   # a miss is told too
    apply_action(s, Q13, "step", {"to": [9, 10]}, FX)
    apply_action(s, Q13, "step", {"to": [9, 11]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp - 1                       # the 5, the second time


def test_a_helmet_turns_everything_but_a_6(rig):
    s = walking(slots={"mainHand": "Shortsword", "offHand": None, "body": "Plate Mail", "accessory": None})
    hp = s["heroes"]["barbarian"]["hp"]
    rig(reds=(5, 6))
    apply_action(s, Q13, "step", {"to": [9, 11]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp
    apply_action(s, Q13, "step", {"to": [9, 10]}, FX)
    apply_action(s, Q13, "step", {"to": [9, 11]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp - 1


def test_monsters_are_not_affected_and_a_search_does_not_find_them():
    s = new_game(Q13)
    assert traps.found_by_search(s, Q13, {"9,11", "9,10", "9,12"}) == []
    assert traps.square_trap(s, Q13, 9, 11) is None      # not a trap anything springs (monsters never do anyway)


def test_the_spirit_blade_is_found_by_a_search_and_carried_home_wins():
    s = new_game(Q13)
    s["heroes"]["barbarian"]["weapons"] = ["Broadsword", "Spirit Blade"]     # what the search of room V gives
    st = s["board"]["stairs"]
    for h in s["heroes"].values():
        h.update(x=st["x"], y=st["y"])
    ending.check(s, Q13)
    assert s["questOver"]["outcome"] == "won"
    s["heroes"]["barbarian"]["weapons"] = ["Broadsword"]
    ending.check(s, Q13)
    assert "questOver" not in s
