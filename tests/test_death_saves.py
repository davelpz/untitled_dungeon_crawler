"""The moment of death (GDD v1.4 section 3.3): when a hero drops to 0 HP, if they carry a Potion of Healing
in their Backpack they join game/state.dying and may drink it immediately (+4 HP) to survive; otherwise they
fall for the rest of the quest."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, orc, turn_of, zturn

from hqgm.actions import apply_action
from hqgm.rules import Illegal, effects
from hqgm.rules import zargon as rz
from hqgm.rules.options import death_saves, hero_options


def fallen(s: dict, hid: str) -> dict:
    """Knock ``hid`` down to 0 HP the way a monster's blow does."""
    s["heroes"][hid]["hp"] = 1
    effects.damage_hero(s, hid, 5, "A blow")
    return s


def labels(s: dict, hid: str) -> list[dict]:
    return next((d["choices"] for d in death_saves(s) if d["hero"] == hid), [])


def test_a_fallen_hero_with_a_healing_potion_is_offered_a_death_save():
    s = turn_of("barbarian")
    s["items"] = {"wizard": ["Potion of Healing"]}
    fallen(s, "wizard")
    assert s["dying"] == ["wizard"] and not s["heroes"]["wizard"]["alive"]
    choices = labels(s, "wizard")
    assert [c["label"] for c in choices] == ["Drink Potion of Healing (+4 HP)"]
    assert choices[0]["args"] == {"hero": "wizard", "item": "Potion of Healing"}
    assert hero_options(s)["dying"][0]["hero"] == "wizard"


def test_a_fallen_hero_without_a_healing_potion_has_no_death_save():
    s = fallen(turn_of("barbarian"), "elf")
    assert labels(s, "elf") == [] and death_saves(s) == []


def test_drinking_a_potion_of_healing_at_0_hp_restores_4_hp_off_turn():
    s = turn_of("barbarian")
    s["items"] = {"dwarf": ["Potion of Healing"]}
    fallen(s, "dwarf")
    apply_action(s, QUEST, "use_item", {"hero": "dwarf", "item": "Potion of Healing"}, FX)
    assert s["heroes"]["dwarf"]["alive"] and s["heroes"]["dwarf"]["hp"] == 4
    assert death_saves(s) == [] and s["active"] == "barbarian"


def test_letting_a_hero_fall_ends_the_moment():
    s = turn_of("barbarian")
    s["items"] = {"wizard": ["Potion of Healing"]}
    fallen(s, "wizard")
    apply_action(s, QUEST, "let_fall", {"hero": "wizard"}, FX)
    assert death_saves(s) == [] and not s["heroes"]["wizard"]["alive"]
    assert "No one can save the Wizard" in s["log"][-1]["m"]
    with pytest.raises(Illegal, match="not at the moment of death"):
        apply_action(s, QUEST, "let_fall", {"hero": "wizard"}, FX)


def test_a_hero_felled_on_zargons_turn_is_dying_and_go_waits_for_the_players(rig):
    rig(reds=(18, 4, 4))
    s = zturn(orc("or9", 3, 15))
    s["items"] = {"wizard": ["Potion of Healing"]}
    s["heroes"]["wizard"]["hp"] = 1
    rz.zargon_turn(s, QUEST, [{"monster": "or9", "attack": "wizard"}], "", FX)
    assert s["dying"] == ["wizard"] and not s["heroes"]["wizard"]["alive"]
    assert rz.next_step(s) == {"do": "wait", "why": "the players decide whether to save the Wizard"}
    assert "Wizard is at the moment of death" in rz.situation(s, QUEST)["summary"]
