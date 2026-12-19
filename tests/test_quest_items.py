"""Quest items and the stone potion (issue #43, Quest 7 note C): an item that is not a card, carried under a
vague name, whose effect (a ``do`` list in the quest file's ``questItems``) is unknown until it is used; and the
``stone`` effect it gives: the hero skips five of their own turns and cannot be harmed, then comes back to life."""

from __future__ import annotations

import copy
import json

import pytest
from rigs import FX, QUEST, orc, turn_of, zturn

from hqgm import quests
from hqgm.actions import apply_action
from hqgm.rules import Illegal, combat, effects, events
from hqgm.rules import zargon as rz
from hqgm.rules.items import use_item
from hqgm.rules.options import hero_options
from hqgm.rules.spells import cast_dread_spell

FLASK = "Flask of Purple Liquid"


def flask_quest() -> dict:
    q = copy.deepcopy(QUEST)
    q["questItems"] = {FLASK: {"do": [
        {"do": "scroll", "title": "A terrible taste", "text": "The hero turns into a stone statue!"},
        {"do": "stone", "turns": 5}]}}
    return q


Q = flask_quest()


def carrying(state: dict, hero: str = "wizard") -> dict:
    """The hero holds the flask, handed out as note C does (its name joins game/state questItems)."""
    events.apply(state, Q, "C", [{"do": "give", "item": FLASK, "to": hero}], hero, FX, 5, 0)
    return state


def drink(state: dict, hero: str = "wizard") -> dict:
    return use_item(state, Q, hero, FLASK, None, 5, 0)


# ----- the item -----

def test_the_effect_stays_secret_until_the_flask_is_drunk():
    s = turn_of("barbarian")
    events.apply(s, Q, "C", [{"do": "give", "item": FLASK, "to": "wizard"}], "wizard", FX, 5, 0)
    assert s["items"]["wizard"] == [FLASK] and s["questItems"] == [FLASK]
    assert "stone" not in json.dumps(s)                              # nothing in game/state says what it does
    item_opt = hero_options(s)["heroes"]["wizard"]["items"][0]
    assert item_opt["name"] == FLASK and item_opt["use"] is True and item_opt["target"] is None and item_opt["worn"] is False


def test_drinking_it_on_your_own_turn_turns_you_to_stone_and_ends_the_turn():
    s = carrying(turn_of("wizard"))
    out = drink(s)
    w = s["heroes"]["wizard"]
    assert effects.get(w, "stone")[0]["turns"] == 5 and s["items"]["wizard"] == []
    assert s["itemsUsed"]["wizard"] == [FLASK] and s["note"]["title"] == "A terrible taste"
    assert s["active"] != "wizard" and [e["do"] for e in out["effects"]] == ["scroll", "stone"]


def test_drinking_it_on_another_heros_turn_leaves_that_turn_alone():
    s = carrying(turn_of("barbarian"))
    drink(s)
    assert s["active"] == "barbarian" and effects.has(s["heroes"]["wizard"], "stone")


def test_an_item_that_is_neither_card_nor_quest_item_still_asks_zargon():
    s = turn_of("wizard")
    s["items"] = {"wizard": ["Strange Pebble"]}
    assert "needs_ruling" in use_item(s, Q, "wizard", "Strange Pebble", None, 5, 0)


# ----- five of the hero's own turns -----

def test_five_of_their_own_turns_are_skipped_then_they_come_back_to_life():
    s = carrying(turn_of("wizard"))
    drink(s)
    w = s["heroes"]["wizard"]
    for left in (4, 3, 2, 1, 0):
        assert effects.hero_turn_starts(s, "wizard").startswith("is a stone statue")
        assert effects.get(w, "stone")[0]["turns"] == left
    assert effects.hero_turn_starts(s, "wizard") is None             # the sixth turn: flesh again, and plays
    assert not effects.has(w, "stone")
    assert any("comes back to life" in e["m"] for e in s["log"])


def test_a_whole_round_skips_the_stone_hero(rig):
    rig(reds=(1,))
    s = carrying(turn_of("barbarian"))
    drink(s)
    for _ in range(3):                                               # Barbarian, Dwarf, Elf end their turns
        apply_action(s, Q, "end_turn", {}, FX)
    # The Wizard's turn was skipped; with no monsters Zargon's turn passes, and round 2 starts.
    assert (s["round"], s["active"]) == (2, "barbarian")
    assert effects.get(s["heroes"]["wizard"], "stone")[0]["turns"] == 4
    assert any("Wizard is a stone statue (4 more turns)" in e["m"] for e in s["log"])


# ----- cannot be harmed -----

def test_a_stone_hero_cannot_be_harmed():
    s = carrying(zturn(orc("or9", 3, 15)))
    drink(s)
    w = s["heroes"]["wizard"]
    assert effects.damage_hero(s, "wizard", 3, "A spear trap") == 0 and w["hp"] == w["maxHp"]
    with pytest.raises(Illegal, match="stone statue and cannot be harmed"):
        rz.zargon_turn(s, Q, [{"monster": "or9", "attack": "wizard"}], "", FX)
    with pytest.raises(Illegal, match="stone statue and cannot be harmed"):
        cast_dread_spell(s, Q, "or9", "Sleep", "wizard", FX)
    effects.add(w, "fear", "Fear")                                    # a spell over an area: no harmful effect
    assert not effects.has(w, "fear")


def test_an_attack_already_waiting_does_no_damage_to_a_statue(rig):
    rig(reds=(20, 6, 6))
    s = zturn(orc("or9", 3, 15))
    effects.add(s["heroes"]["wizard"], "stone", FLASK, turns=5)
    before = s["heroes"]["wizard"]["hp"]
    res, _, _ = combat.resolve_monster_attack(s, "or9", "wizard")
    assert res["damage"] == 0 and s["heroes"]["wizard"]["hp"] == before


# ----- the quest file -----

def test_the_quest_checker_knows_quest_items():
    q = copy.deepcopy(Q)
    q["notes"]["B"]["do"] = [{"do": "give", "item": FLASK, "to": "searcher"}]
    assert quests.validate(q) == []
    q["questItems"]["Potion of Healing"] = {"do": []}
    q["questItems"]["Odd Rock"] = {"do": [{"do": "stone", "turns": 0}, {"do": "explode"}]}
    errors = "\n".join(quests.validate(q))
    assert "a card has that name" in errors and "stone turns must be a whole number above 0" in errors
    assert "unknown effect 'explode'" in errors
    q = copy.deepcopy(Q)
    q["notes"]["B"]["do"] = [{"do": "give", "item": "Purple Thing"}]
    assert any("no card or quest item" in e for e in quests.validate(q))
