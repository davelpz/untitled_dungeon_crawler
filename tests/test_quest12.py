"""Quest 12, Barak Tor: the falling block that drops by itself once every hero has passed it (note C, issue #40),
the Witch Lord woken by entering his tomb (note D), the Star of the West the zombie holds (note B), handed in at
the end, and the false doors (note A)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rigs import FX

from hqgm.actions import apply_action
from hqgm.quests import validate
from hqgm.rules import Illegal, ending, events, traps
from hqgm.rules import campaign as camp
from hqgm.rules import effects as fx_
from hqgm.rules.figures import rubble
from hqgm.rules.intents import new_game
from hqgm.server import browser_view
from hqgm.store import Doc

Q12 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest12.json")
                 .read_text(encoding="utf-8"))
HEROES = ("barbarian", "dwarf", "elf", "wizard")


def turn_of(s: dict, hero: str, x: int, y: int, moves: int = 6) -> dict:
    """It is ``hero``'s turn, standing on (x, y) with ``moves`` squares to go."""
    s["active"] = hero
    s["turn"].update(hero=hero, moveRoll=moves, moveLeft=moves, moved=False, sx=x, sy=y)
    s["heroes"][hero].update(x=x, y=y)
    return s


def test_quest_12_is_valid():
    assert validate(Q12) == []
    assert [d["key"] for d in Q12["doors"] if d.get("false")] == ["H:18:1", "H:22:1", "V:25:7"]
    assert Q12["traps"][0] == {"x": 0, "y": 0, "kind": "block", "auto": True}
    assert Q12["questItems"] == {"Star of the West": {}} and Q12["wandering"] == "skeleton"
    wl = Q12["notes"]["D"]["do"][0]["monster"]
    assert (wl["movement"], wl["power"], wl["harmedOnlyBy"]) == (1, 3, "Spirit Blade")


# ----- note C: the block that drops behind the heroes -----

def test_the_block_is_not_sprung_by_a_hero_stepping_onto_it(rig):
    s = turn_of(new_game(Q12), "barbarian", 0, 1)
    hp = s["heroes"]["barbarian"]["hp"]
    rig()
    apply_action(s, Q12, "step", {"to": [0, 0]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp and s["turn"]["moveLeft"] == 5     # no roll, he walks on
    assert "0,0" not in (s.get("traps") or {}) and s["trapWatch"] == {"0,0": ["barbarian"]}


def test_it_falls_once_every_hero_has_passed_and_nobody_stands_on_it(rig):
    rig()
    s = new_game(Q12)
    for h in HEROES[:3]:
        s["heroes"][h].update(x=2, y=0)                # already through, beyond the corner
    s["trapWatch"] = {"0,0": list(HEROES[:3])}
    turn_of(s, "wizard", 0, 1)
    apply_action(s, Q12, "step", {"to": [0, 0]}, FX)
    assert "0,0" not in rubble(s)                       # the Wizard is standing on it
    apply_action(s, Q12, "step", {"to": [1, 0]}, FX)
    assert "0,0" in rubble(s) and s["traps"]["0,0"]["sprung"]   # down behind him, for good
    assert "trapWatch" not in s and s["note"]["title"] == "The ceiling collapses!"
    with pytest.raises(Illegal, match="fallen rubble"):
        apply_action(s, Q12, "step", {"to": [0, 0]}, FX)


def test_it_waits_for_a_hero_who_has_not_come_past_and_not_for_a_fallen_one():
    s = new_game(Q12)
    s["trapWatch"] = {"0,0": ["barbarian", "dwarf", "elf"]}
    for h in HEROES:
        s["heroes"][h].update(x=2, y=0)
    assert traps.drop_behind(s, Q12) == []              # the Wizard is still on the other side
    s["heroes"]["wizard"].update(alive=False, body=0)
    assert traps.drop_behind(s, Q12) == ["0,0"]         # he fell: nobody else is coming


def test_a_search_for_traps_does_not_find_it():
    s = new_game(Q12)
    assert traps.found_by_search(s, Q12, {"0,0", "1,0", "0,1"}) == []
    assert "0,0" not in (s.get("traps") or {})


def test_the_board_never_learns_where_it_is():
    """trapWatch is keyed by the hidden trap's square: browser_view strips it."""
    s = new_game(Q12)
    s["trapWatch"] = {"0,0": ["barbarian"]}
    s["turn"]["watched"] = ["0,0"]
    out = browser_view("game/state", Doc(data=s))
    assert out is not None and "trapWatch" not in out and "watched" not in out["turn"]
    assert s["trapWatch"] and s["turn"]["watched"]                              # the stored state keeps both


def test_a_move_taken_back_has_not_passed_it_and_one_that_brought_it_down_cannot_be(rig):
    rig()
    s = turn_of(new_game(Q12), "barbarian", 0, 1)
    apply_action(s, Q12, "step", {"to": [0, 0]}, FX)
    apply_action(s, Q12, "undo_move", {}, FX)
    assert "trapWatch" not in s and "watched" not in s["turn"]
    s["trapWatch"] = {"0,0": ["dwarf", "elf", "wizard"]}
    for h in ("dwarf", "elf", "wizard"):
        s["heroes"][h].update(x=3, y=0)
    apply_action(s, Q12, "step", {"to": [0, 0]}, FX)
    apply_action(s, Q12, "step", {"to": [1, 0]}, FX)
    assert "0,0" in rubble(s)
    with pytest.raises(Illegal, match="cannot be taken back"):
        apply_action(s, Q12, "undo_move", {}, FX)


# ----- note D: the Witch Lord -----

def test_the_first_hero_into_the_tomb_wakes_the_witch_lord_whom_only_the_spirit_blade_harms():
    s = new_game(Q12)
    s["heroes"]["elf"].update(x=4, y=12)               # in the tomb room (L)
    events.check(s, Q12, FX, 5, 0)
    wl = s["monsters"]["witch_lord"]
    assert (wl["x"], wl["y"], wl["name"]) == (1, 10, "Witch Lord")
    assert s["note"]["title"] == "The Witch Lord awakes!"
    assert fx_.immune(wl, weapon="Broadsword") == "Nothing harms Witch Lord but the Spirit Blade."
    assert fx_.immune(wl, spell="Sleep") is not None
    assert fx_.immune(wl, weapon="Spirit Blade") is None


# ----- note B: the Star of the West -----

def test_the_zombies_killer_takes_the_star_and_carrying_it_home_wins():
    s = new_game(Q12)
    zo = next(m for m in Q12["monsters"] if m["id"] == "zo3")
    s["monsters"]["zo3"] = {**zo, "name": None, "maxBody": 1}
    fx_.record_kill(s, "zo3", s["monsters"]["zo3"], "dwarf")
    events.check(s, Q12, FX, 5, 0)
    assert "Star of the West" in s["items"]["dwarf"]
    assert "Star of the West" not in (s.get("questItems") or [])    # nothing to use: only carried
    st = s["board"]["stairs"]
    for h in s["heroes"].values():
        h.update(x=st["x"], y=st["y"])
    ending.check(s, Q12)
    assert s["questOver"]["outcome"] == "won"


def test_the_star_is_handed_in_and_the_200_gold_split():
    c = camp.new_campaign()
    s = new_game(Q12)
    s["items"] = {"dwarf": ["Star of the West", "Potion of Healing"]}
    camp.end_quest(c, s, Q12, "won")
    assert c["heroes"]["dwarf"]["items"] == ["Potion of Healing"]
    assert all(c["heroes"][h]["gold"] == 50 for h in HEROES)


# ----- note A: false doors -----

def test_a_false_door_never_opens():
    s = turn_of(new_game(Q12), "barbarian", 18, 0)
    with pytest.raises(Illegal):
        apply_action(s, Q12, "open_door", {"key": "H:18:1"}, FX)


def test_a_treasure_item_must_be_a_card_or_a_quest_item():
    """Quest 12's staff once went out as "Wizard\u00e2\u20ac\u2122s Staff" (its apostrophe mangled) and showed as a blank card."""
    q = json.loads(json.dumps(Q12))
    q["notes"]["E"]["items"] = ["Wizard\u00e2\u20ac\u2122s Staff"]
    assert validate(q) == ["note E: item 'Wizard\u00e2\u20ac\u2122s Staff' is not a card or a quest item (questItems)"]
