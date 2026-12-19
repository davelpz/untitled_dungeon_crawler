"""Quest 11, Bastion of Dread: the gargoyle a trapped chest wakes (note B), Orc's Bane for whoever kills the Dread
warrior by the throne (note C), the bounty by monster type, and the win (every monster dead, a statue that never
woke aside)."""

from __future__ import annotations

import json
from pathlib import Path

from rigs import FX

from hqgm.actions import apply_action
from hqgm.quests import validate
from hqgm.rules import effects as fx_
from hqgm.rules import ending, events, traps
from hqgm.rules.campaign import quest_rewards
from hqgm.rules.figures import search_refusal
from hqgm.rules.intents import new_game
from hqgm.rules.options import turn_options
from hqgm.rules.search import resolve_request
from hqgm.rules.turns import end_turn

Q11 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest11.json")
                 .read_text(encoding="utf-8"))


def in_the_gargoyles_room(hero: str = "dwarf", x: int = 6, y: int = 10) -> dict:
    """Quest 11 with ``hero`` in the small room behind the secret door (5-6, 10-12), the sleeping gargoyle on
    5,12 and the trapped chest on 5,10; it is that hero's turn."""
    s = new_game(Q11)
    s["active"] = hero
    s["turn"].update(hero=hero, moveLeft=0)
    s["heroes"][hero].update(x=x, y=y)
    g = next(m for m in Q11["monsters"] if m["id"] == "ga1")
    from hqgm import roster
    base = roster.new_monster(g["t"], g["id"], g["x"], g["y"])
    s["monsters"]["ga1"] = {**base, **{k: v for k, v in g.items() if k not in ("x", "y")}}
    return s


def test_quest_11_is_valid_with_its_monsters_and_bounty():
    assert validate(Q11) == []
    kinds = [m["t"] for m in Q11["monsters"]]
    assert (kinds.count("goblin"), kinds.count("orc"), kinds.count("dread_warrior"), kinds.count("abomination"),
            kinds.count("gargoyle")) == (9, 7, 4, 2, 1)
    assert Q11["bounty"] == {"goblin": 10, "orc": 20, "abomination": 30, "dread_warrior": 50}
    assert Q11["wandering"] == "abomination" and Q11["secretDoors"][0]["key"] == "V:5:11"


def test_searching_the_chest_wakes_the_gargoyle_which_steps_up_and_attacks_at_once(rig):
    s = in_the_gargoyles_room(x=6, y=10)              # not next to the gargoyle: it comes to the searcher
    s["requests"] = [{"hero": "dwarf", "kind": "treasure", "round": 1, "x": 6, "y": 10}]
    rig(reds=(18, 4, 4, 4))
    out, _ = resolve_request(s, Q11, None, None, None, 6, 0, FX)
    woke, hit = out["trapSprung"]["effects"]
    assert woke["woke"] == "ga1" and hit["attack"] == "dwarf"
    g = s["monsters"]["ga1"]
    assert abs(g["x"] - 6) + abs(g["y"] - 10) == 1 and "statue" not in g   # beside the Dwarf; it can be hurt now
    assert s["fx"]["ev"][0]["type"] == "move" and s["fx"]["ev"][1]["type"] == "mattack"
    assert s["fx"]["ev"][1]["d"]["id"] == "dwarf" and s["fx"]["ev"][1]["hit"] is True


def test_a_disarmed_chest_tells_the_hero_what_it_would_have_done_and_the_gargoyle_sleeps_on(rig):
    s = in_the_gargoyles_room()
    traps.found_by_search(s, Q11, {"5,10"})
    rig(reds=(5,))                                     # Dwarf succeeds on 2-6
    apply_action(s, Q11, "disarm", {"hero": "dwarf", "trap": [5, 10]}, FX)
    assert "B" in s["trapsDisarmed"] and s["note"]["title"] == "Trap disarmed"
    assert "would have sprung to life" in s["note"]["text"]
    assert s["monsters"]["ga1"]["statue"] == "asleep"
    assert fx_.damage_monster(s, "ga1", 3, "Test") == 0                    # still stone


def test_a_failed_disarm_wakes_the_gargoyle_instead_of_hurting_the_dwarf(rig):
    s = in_the_gargoyles_room()
    traps.found_by_search(s, Q11, {"5,10"})
    hp = s["heroes"]["dwarf"]["hp"]
    rig(reds=(1, 1))                                   # roll 1 fails disarm; roll 1 makes gargoyle's blow miss
    apply_action(s, Q11, "disarm", {"hero": "dwarf", "trap": [5, 10]}, FX)
    assert s["heroes"]["dwarf"]["hp"] == hp and "statue" not in s["monsters"]["ga1"]
    assert [e["type"] for e in s["fx"]["ev"]] == ["move", "mattack"]   # it stepped up and struck


def test_orcs_bane_goes_to_whoever_kills_the_dread_warrior_by_the_throne():
    from hqgm import roster
    s = new_game(Q11)
    dw = next(m for m in Q11["monsters"] if m["id"] == "dw1")
    s["monsters"]["dw1"] = {**roster.new_monster(dw["t"], dw["id"], dw["x"], dw["y"]), **dw}
    fx_.damage_monster(s, "dw1", 99, "Test", by="elf")
    events.check(s, Q11, FX, 5, 0)
    assert "Orc’s Bane" in s["items"]["elf"] and s["note"]["title"] == "Orc's Bane"


def test_the_bounty_pays_the_killer_by_monster_type():
    s = new_game(Q11)
    s["killedBy"] = {"go1": "barbarian", "go2": "barbarian", "or1": "elf", "dw2": "elf", "ab1": "wizard"}
    s["killedType"] = {"go1": "goblin", "go2": "goblin", "or1": "orc", "dw2": "dread_warrior", "ab1": "abomination"}
    assert quest_rewards(s, Q11, "won")["gold"] == {"barbarian": 20, "elf": 70, "wizard": 30}


def test_every_monster_dead_wins_even_if_the_gargoyle_never_woke():
    s = new_game(Q11)
    s["dead"] = [m["id"] for m in Q11["monsters"] if m["id"] != "ga1"]
    for h in s["heroes"].values():
        h.update(x=7, y=10)                            # on the stairway
    assert ending.outcome(s, Q11) is not None          # the sleeping statue is part of the room
    s["monsters"]["ga1"] = {"id": "ga1", "t": "gargoyle", "x": 5, "y": 12, "statue": "awake"}
    assert ending.outcome(s, Q11) is None              # woken, it must be destroyed too


def test_the_sleeping_gargoyle_does_not_stop_a_search_in_its_room_but_an_awake_one_does():
    # Dave, 11 Dec 2026: no search was offered in the gargoyle's room, so nobody could search the chest that
    # wakes it. A statue still asleep looks like stone to the heroes (Quests 5 and 11).
    s = in_the_gargoyles_room(x=6, y=10)
    sees = lambda a, b: True                                  # noqa: E731  (the gargoyle is in plain sight)
    assert {k: search_refusal(s, "dwarf", k, sees) for k in ("treasure", "traps", "secret")} == \
        {"treasure": None, "traps": None, "secret": None}
    assert turn_options(s)["searchTreasure"] is True
    s["monsters"]["ga1"]["statue"] = "awake"
    assert search_refusal(s, "dwarf", "treasure", sees) == "A monster is in this room."
    assert search_refusal(s, "dwarf", "traps", sees) == "A monster is in sight."


def test_zargons_turn_passes_when_only_the_sleeping_gargoyle_is_on_the_board():
    # Dave, 11 Dec 2026: with only the sleeping gargoyle left, every round asked for "go" with nothing to do.
    s = in_the_gargoyles_room(x=6, y=10)
    s["active"] = s["order"][-1]
    s["turn"]["hero"] = s["active"]
    end_turn(s)
    assert any("Nothing stirs. Malakor's turn passes." in e["m"] for e in s["log"])
    s = in_the_gargoyles_room(x=6, y=10)
    s["monsters"]["ga1"]["statue"] = "awake"                  # once it wakes, Zargon plays it
    s["active"] = s["order"][-1]
    s["turn"]["hero"] = s["active"]
    end_turn(s)
    assert s["phase"] == "zargon"
