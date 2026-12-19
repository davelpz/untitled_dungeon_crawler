"""Quest events (issue #6, hqgm/rules/events.py): triggers, effects, and the quest and monster fields Quests 5
to 14 need. Built on Quests 1 and 2 with small additions, so each test names the quest it stands in for."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from rigs import FX, orc, turn_of

from hqgm import quests
from hqgm.actions import apply_action
from hqgm.rules import Illegal, combat, events
from hqgm.rules import effects as fx_
from hqgm.rules import zargon as rz
from hqgm.rules.intents import new_game, open_door, request
from hqgm.rules.items import use_item
from hqgm.rules.options import turn_options
from hqgm.rules.search import resolve_request
from hqgm.rules.spells import cast_dread_spell, cast_hero_spell

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
Q2 = json.loads((ROOT / "data" / "quests" / "base" / "quest2.json").read_text(encoding="utf-8"))


def quest(base: dict, **extra) -> dict:
    q = copy.deepcopy(base)
    for k, v in extra.items():
        if k in ("notes", "letters"):
            q[k].update(v)
        else:
            q[k] = v
    return q


def check(s: dict, q: dict) -> list[dict]:
    return events.check(s, q, FX, 5, 0)


def witch_lord(x: int, y: int, **kw) -> dict:
    return {"id": "wl", "t": "dread_warrior", "x": x, "y": y, "name": "Witch Lord", "hp": 18, "maxHp": 18,
            "movement": 1, "accuracy": 3, "power": 3, "evasion": 12, "armor": 3, "harmedOnlyBy": "Spirit Blade", **kw}


# ----- Quest 2: the alarm now plays by itself -----

def test_opening_sir_ragnars_cell_sounds_the_alarm_by_itself():
    s = new_game(Q2)
    s["heroes"]["barbarian"].update(x=7, y=11)              # in room N, next to the cell door V:7:11
    s["doors"]["V:7:11"] = "closed"
    apply_action(s, Q2, "open_door", {"key": "V:7:11"}, FX)
    assert "X" in s["notesTaken"] and s["note"]["title"] == "Alarm!"
    assert s["allies"]["ragnar"]["escort"] == "barbarian"
    assert (s["allies"]["ragnar"]["color"], s["allies"]["ragnar"]["init"]) == ("#8a6d1f", "R")
    assert all(v == "open" for v in s["doors"].values())
    assert check(s, Q2) == []                                # once only


def test_a_quest_map_saved_in_the_old_note_format_still_plays_with_trigger_event():
    old = quest(Q2)
    old["notes"]["X"] = {"kind": "event", "text": "Finding Sir Ragnar.", "revealAll": True, "openAllDoors": True,
                         "title": "Alarm!", "scroll": "An alarm!",
                         "ally": {"id": "ragnar", "name": "Sir Ragnar", "x": 5, "y": 11}}
    s = new_game(old)
    out = rz.trigger_event(s, old, "X", 9, 0)
    assert out["ally"]["name"] == "Sir Ragnar" and s["note"]["text"] == "An alarm!" and out["doorsOpened"]
    assert check(s, old) == []                                # no "when": it never plays by itself


def test_no_treasure_search_in_the_cell():
    s = turn_of("barbarian")
    s["heroes"]["barbarian"].update(x=5, y=12)                # room M, Sir Ragnar's cell
    with pytest.raises(Illegal, match="cannot search for treasure"):
        request(s, "treasure", quest=Q2)


# ----- Quests 5 and 11: statues -----

def statue_state(q: dict) -> dict:
    s = new_game(q)
    s["monsters"]["ga1"] = {"id": "ga1", "t": "gargoyle", "x": 2, "y": 12, "name": None, "hp": 14, "maxHp": 14,
                            "movement": 5, "accuracy": 3, "power": 3, "evasion": 12, "armor": 3, "statue": "asleep"}
    return s


def test_a_statue_wakes_when_its_door_opens_and_is_unharmed_until_it_acts():
    q = quest(Q1, letters={"S": [2, 11]},
              notes={"S": {"kind": "event", "text": "The gargoyle wakes.", "when": {"door": "V:1:11"},
                           "do": [{"do": "wake", "monster": "ga1"}]}})
    s = statue_state(q)
    assert fx_.damage_monster(s, "ga1", 3, "Test") == 0                        # stone
    s.update(phase="zargon", active=None, turn=None)
    with pytest.raises(Illegal, match="statue"):
        rz.zargon_turn(copy.deepcopy(s), q, [{"monster": "ga1", "to": [2, 11]}], "", FX)
    s["doors"]["V:1:11"] = "open"
    check(s, q)
    assert s["monsters"]["ga1"]["statue"] == "awake"
    assert fx_.damage_monster(s, "ga1", 3, "Test") == 0                        # awake, but has not acted
    rz.zargon_turn(s, q, [{"monster": "ga1", "to": [2, 11]}], "", FX)
    assert "statue" not in s["monsters"]["ga1"] and fx_.damage_monster(s, "ga1", 1, "Test") == 1


def test_a_trapped_chest_can_wake_a_statue_that_attacks_the_searcher(rig):
    """Quest 11's B: searching before the trap is disarmed wakes the gargoyle, which attacks at once."""
    q = quest(Q2)
    q["notes"]["A"] = {"kind": "treasure", "text": "The chest is a trap.", "gold": 0,
                       "trap": {"text": "The gargoyle springs to life!",
                                "do": [{"do": "wake", "monster": "ga1"}, {"do": "attack", "monster": "ga1", "hero": "searcher"}]}}
    s = statue_state(q)
    s["heroes"]["elf"].update(x=3, y=12)
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 3, "y": 12}]
    rig(reds=(18, 4, 4, 4))
    out, _ = resolve_request(s, q, None, None, None, 6, 0, FX)
    assert out["trapSprung"]["effects"][1]["hit"] is True and out["trapSprung"]["effects"][1]["damage"] > 0
    assert "statue" not in s["monsters"]["ga1"]                                # it attacked: it can be hurt now


# ----- Quests 12 and 14: the Witch Lord -----

def test_entering_the_tomb_raises_the_witch_lord_with_a_read_aloud_scroll():
    q = quest(Q1, letters={"T": [10, 16]},
              notes={"T": {"kind": "event", "text": "The Witch Lord wakes.", "when": {"enter": "T"},
                           "do": [{"do": "placeMonster", "monster": witch_lord(11, 16)},
                                  {"do": "scroll", "title": "The seal is broken",
                                   "text": "Now he has awoken, and you must run."}]}})
    s = new_game(q)
    assert check(s, q) == []
    s["heroes"]["dwarf"].update(x=9, y=15)                                     # into room Q
    played = check(s, q)
    assert played[0]["event"] == "T" and s["monsters"]["wl"]["harmedOnlyBy"] == "Spirit Blade"
    assert s["note"]["title"] == "The seal is broken" and s["monsters"]["wl"]["movement"] == 1


def test_only_the_spirit_blade_harms_him_but_the_rod_of_telekinesis_holds_him(rig):
    s = turn_of("wizard", witch_lord(3, 15))
    s["heroes"]["barbarian"].update(x=3, y=14)
    s["heroes"]["wizard"].update(x=2, y=15)
    with pytest.raises(Illegal, match="Nothing harms Witch Lord but the Spirit Blade"):
        combat.attack(s, "wizard", "wl", FX)
    with pytest.raises(Illegal, match="Nothing harms"):
        cast_hero_spell(s, Q1, "wizard", "Tempest", "wl", FX)                   # no damage, still blocked
    s["items"] = {"wizard": ["Rod of Telekinesis"]}
    rig(reds=(1,))                                                             # no 6: he does not resist
    use_item(s, Q1, "wizard", "Rod of Telekinesis", "wl", 5, 0)
    assert s["monsters"]["wl"]["actionsPenalty"] == 1
    s2 = turn_of("barbarian", witch_lord(3, 15))
    s2["heroes"]["barbarian"].update(x=3, y=14, weapon="Spirit Blade")
    s2["heroes"]["barbarian"]["slots"]["mainHand"] = "Spirit Blade"
    rig(reds=(18, 5, 5, 5))
    combat.attack(s2, "barbarian", "wl", FX, weapon="Spirit Blade")
    assert "wl" not in s2["monsters"] or s2["monsters"]["wl"]["hp"] < 18


def test_the_board_offers_only_the_weapon_that_can_harm_him():
    s = turn_of("barbarian", witch_lord(3, 15))
    s["heroes"]["barbarian"].update(x=3, y=14, weapon="Spirit Blade")
    s["heroes"]["barbarian"]["slots"]["mainHand"] = "Spirit Blade"
    opts = turn_options(s)["attacks"]["wl"]
    assert len(opts) == 1 and opts[0]["weapon"] == "Spirit Blade" and opts[0]["how"] == "melee"
    s["heroes"]["barbarian"]["slots"]["mainHand"] = "Broadsword"
    s["heroes"]["barbarian"]["weapon"] = "Broadsword"
    assert "wl" not in turn_options(s)["attacks"]


def test_fire_spells_do_not_affect_balur():
    balur = orc("balur", 3, 15, name="Balur", immune=["Fire"])
    s = turn_of("wizard", balur)
    s["heroes"]["wizard"].update(x=2, y=15)
    with pytest.raises(Illegal, match="no Fire magic"):
        cast_hero_spell(s, Q1, "wizard", "Fireball", "balur", FX)
    cast_hero_spell(s, Q1, "wizard", "Tempest", "balur", FX)                    # Air works
    assert s["monsters"]["balur"]["actionsPenalty"] == 1


def test_a_monster_with_its_own_spell_list_casts_only_those_as_often_as_the_quest_says():
    s = new_game(Q1)
    s.update(phase="zargon", active=None, turn=None)
    s["monsters"] = {"wl": witch_lord(3, 15, spells={"Fear": 2, "Summon Undead": 1})}
    s["heroes"]["elf"].update(x=3, y=14)
    cast_dread_spell(s, Q1, "wl", "Fear", "elf", FX)
    s["monsters"]["wl"].pop("castRound")
    cast_dread_spell(s, Q1, "wl", "Fear", "elf", FX)
    s["monsters"]["wl"].pop("castRound")
    with pytest.raises(Illegal, match="already cast Fear 2 times"):
        cast_dread_spell(s, Q1, "wl", "Fear", "elf", FX)
    with pytest.raises(Illegal, match="does not know Sleep"):
        cast_dread_spell(s, Q1, "wl", "Sleep", "elf", FX)


# ----- prizes and treasure that waits -----

def test_a_prize_goes_to_the_hero_who_kills_the_monster():
    """Quest 11's C: Orc's Bane for whoever kills the Dread warrior. Quest 6: Grak's cloak for the Wizard."""
    q = quest(Q1, letters={"P": [1, 1]},
              notes={"P": {"kind": "event", "text": "The Dread warrior's sword.", "when": {"killed": ["or1"]},
                           "do": [{"do": "give", "item": "Orc's Bane", "to": "killer", "monster": "or1"},
                                  {"do": "give", "item": "Wizard's Cloak", "to": "wizard"}]}})
    s = turn_of("elf", orc("or1", 3, 15))
    fx_.damage_monster(s, "or1", 99, "Test", by="elf")
    check(s, q)
    assert "Orc's Bane" in s["items"]["elf"] and "Wizard's Cloak" in s["items"]["wizard"]


def test_treasure_found_only_once_its_guardian_is_destroyed():
    """Quest 7's D (Wardoz), Quest 10's A (two Dread warriors)."""
    q = quest(Q1)
    q["notes"]["D"]["requires"] = {"killed": ["mu2"]}
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=10, y=4)                                       # room E
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 10, "y": 4}]
    out, _ = resolve_request(s, q, None, None, None, 5, 0, FX)
    assert out["waitingFor"] == ["mu2"] and s["heroes"]["elf"]["gold"] == 0
    s["dead"].append("mu2")
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 10, "y": 4}]
    out, _ = resolve_request(s, q, None, None, None, 6, 0, FX)
    assert out["gold"] == 84


def test_a_treasure_search_can_reveal_a_secret_door():
    """Quest 5's E: Melar's key, and the throne slides aside."""
    q = quest(Q2)
    q["notes"]["B"]["do"] = [{"do": "revealSecretDoor", "door": "H:8:13"}]
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=19, y=7)
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 19, "y": 7}]
    resolve_request(s, q, None, None, None, 5, 0, FX)
    assert s["doors"]["H:8:13"] == "closed" and s["secretFound"] == ["H:8:13"]     # drawn as a stone door


def test_furniture_that_cannot_slide_stays_put():
    q = quest(Q2)
    f = q["furniture"][0]
    q["notes"]["B"]["do"] = [{"do": "moveFurniture", "furniture": f["id"], "to": [[f["x"], f["y"]]]}]
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=19, y=7)
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 19, "y": 7}]
    s["heroes"]["dwarf"].update(x=f["x"], y=f["y"])                   # someone stands on the only square offered
    out, _ = resolve_request(s, q, None, None, None, 5, 0, FX)
    assert out["effects"][0]["stuck"] and "furnitureMoved" not in s


def test_the_quest_checker_wants_known_furniture_and_squares_for_move_furniture():
    q = quest(Q2)
    q["notes"]["B"]["do"] = [{"do": "moveFurniture", "furniture": "nope", "to": [[30, 1]]}]
    errs = quests.validate(q)
    assert any("'nope' is not in the furniture list" in e for e in errs) and any("off the board" in e for e in errs)


# ----- quest fields -----

def test_false_doors_never_open():
    q = quest(Q1)
    next(d for d in q["doors"] if d["key"] == "H:3:18")["false"] = True
    s = new_game(q)
    s["heroes"]["barbarian"].update(x=3, y=17)
    with pytest.raises(Illegal, match="false"):
        open_door(s, q, "H:3:18")


def test_heroes_can_start_in_a_room_instead_of_the_stairway():
    q = quest(Q1, start=[[5, 14], [6, 14], [5, 15], [6, 15]])
    s = new_game(q)
    assert [(h["x"], h["y"]) for h in s["heroes"].values()] == [(5, 14), (6, 14), (5, 15), (6, 15)]
    assert s["rooms"].get("P") is True


def test_the_quest_checker_knows_the_vocabulary():
    q = quest(Q1, letters={"Z": [1, 1]},
              notes={"Z": {"kind": "event", "text": "Bad.", "when": {"door": "V:99:1"},
                           "do": [{"do": "teleport"}, {"do": "wake", "monster": "sk1"},
                                  {"do": "give", "item": "Golden Spoon", "to": "searcher"}]}},
              wandering=None)
    errors = "\n".join(quests.validate(q))
    for expected in ("not a door of this quest", "unknown effect 'teleport'", "not a sleeping statue",
                     "no card or quest item (questItems) named 'Golden Spoon'", "wanderingText"):
        assert expected in errors
    assert quests.validate(Q2) == []
