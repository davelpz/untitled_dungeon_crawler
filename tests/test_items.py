"""Potions, artifacts, and Backpack item handing (GDD v1.4 section 10)."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, orc, turn_of

from hqgm.actions import apply_action
from hqgm.rules import Illegal, combat, effects
from hqgm.rules.items import give_item, use_item


def test_potions_healing_strength_and_defense():
    s = turn_of("elf")
    s["items"] = {"elf": ["Potion of Healing", "Potion of Strength", "Potion of Defense"]}
    s["heroes"]["elf"].update(hp=0, alive=False)
    with pytest.raises(Illegal, match="Only a Potion of Healing"):
        use_item(s, QUEST, "elf", "Potion of Strength", None, 9, 0)
    # Emergency 0-HP save (free, restores 4 HP):
    use_item(s, QUEST, "elf", "Potion of Healing", None, 9, 0)
    assert s["heroes"]["elf"]["alive"] and s["heroes"]["elf"]["hp"] == 4
    assert s["turn"]["actionsLeft"] == 2
    assert s["itemsUsed"]["elf"] == ["Potion of Healing"] and s["reveal"]["card"] == "Potion of Healing"
    # Free potions on hero's own turn:
    use_item(s, QUEST, "elf", "Potion of Strength", None, 9, 0)
    assert effects.get(s["heroes"]["elf"], "powerBonus")[0]["n"] == 2
    use_item(s, QUEST, "elf", "Potion of Defense", None, 9, 0)
    assert effects.get(s["heroes"]["elf"], "defenseBuff")[0]["evasion"] == 2
    assert s["turn"]["actionsLeft"] == 2


def test_heroic_brew_gives_a_free_attack_action(rig):
    rig(reds=(18, 2, 2, 2))
    s = turn_of("barbarian", orc("or9", 1, 16, hp=30))
    s["heroes"]["barbarian"].update(x=1, y=17)
    s["items"] = {"barbarian": ["Heroic Brew"]}
    use_item(s, QUEST, "barbarian", "Heroic Brew", None, 9, 0)
    assert s["turn"]["actionsLeft"] == 2 and s["turn"]["freeAttacks"] == 1
    # 3 attacks in one turn!
    combat.attack(s, "barbarian", "or9", FX)
    assert s["turn"]["freeAttacks"] == 0 and s["turn"]["actionsLeft"] == 2
    combat.attack(s, "barbarian", "or9", FX)
    assert s["turn"]["actionsLeft"] == 1
    combat.attack(s, "barbarian", "or9", FX)
    assert s["turn"]["actionsLeft"] == 0 and s["turn"]["actionDone"]


def test_rod_of_telekinesis_and_give():
    s = turn_of("dwarf", {"id": "sk9", "t": "skeleton", "x": 3, "y": 14, "name": None,
                          "hp": 6, "maxHp": 6, "movement": 5, "accuracy": 1, "power": 2, "evasion": 10, "armor": 1})
    s["items"] = {"dwarf": ["Rod of Telekinesis", "Potion of Defense"]}
    use_item(s, QUEST, "dwarf", "Rod of Telekinesis", "sk9", 9, 0)
    assert s["monsters"]["sk9"]["actionsPenalty"] == 1 and s["turn"]["actionsLeft"] == 1
    give_item(s, "dwarf", "wizard", "Potion of Defense")
    assert s["items"]["wizard"] == ["Potion of Defense"] and s["items"]["dwarf"] == []
    with pytest.raises(Illegal, match="giver's own turn"):
        give_item(s, "wizard", "elf", "Potion of Defense")


def test_gear_cannot_be_consumed_with_use_item():
    s = turn_of("barbarian")
    s["items"] = {"barbarian": ["Talisman of Lore"]}
    with pytest.raises(Illegal, match="equip it into an active slot"):
        use_item(s, QUEST, "barbarian", "Talisman of Lore", None, 9, 0)


def test_elixir_of_life_revives_a_fallen_ally():
    s = turn_of("elf")
    s["items"] = {"elf": ["Elixir of Life"]}
    with pytest.raises(Illegal, match="fallen hero"):
        use_item(s, QUEST, "elf", "Elixir of Life", "dwarf", 9, 0)
    s["heroes"]["dwarf"].update(hp=0, alive=False)
    use_item(s, QUEST, "elf", "Elixir of Life", "dwarf", 9, 0)
    assert s["heroes"]["dwarf"]["alive"] and s["heroes"]["dwarf"]["hp"] == s["heroes"]["dwarf"]["maxHp"]


def test_giving_backpack_and_equipped_gear():
    s = turn_of("barbarian")
    s["items"] = {"barbarian": ["Wizard\u2019s Staff"]}
    apply_action(s, QUEST, "give_item", {"item": "Wizard\u2019s Staff", "to": "wizard"}, FX)
    assert "Wizard\u2019s Staff" in s["items"]["wizard"]
    assert s["turn"]["actionsLeft"] == 2
    # Giving currently equipped mainHand clears the slot and syncs stats:
    give_item(s, "barbarian", "dwarf", "Shortsword")
    assert s["heroes"]["barbarian"]["slots"]["mainHand"] is None
    assert s["heroes"]["barbarian"]["weapon"] is None
    assert "Shortsword" in s["items"]["dwarf"]
    with pytest.raises(Illegal, match="does not carry"):
        give_item(s, "barbarian", "dwarf", "Shortsword")
