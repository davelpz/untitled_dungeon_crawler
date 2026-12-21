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


def test_rod_of_telekinesis_checks_los_and_restores_between_quests():
    """Issue #5: Rod of Telekinesis requires LoS and returns to the hero's Backpack at end_quest (once per quest)."""
    from hqgm.rules import campaign as camp
    from hqgm.rules.reveal import add_monster

    s = turn_of("wizard")
    s["items"] = {"wizard": ["Rod of Telekinesis"]}
    add_monster(s, {"id": "or1", "t": "orc", "x": 10, "y": 2})  # out of LoS in another room
    with pytest.raises(Illegal, match="cannot see"):
        use_item(s, QUEST, "wizard", "Rod of Telekinesis", "or1", 1, 0)
    s["monsters"]["or1"].update(x=3, y=15)  # inside room O in LoS
    use_item(s, QUEST, "wizard", "Rod of Telekinesis", "or1", 1, 0)
    assert s["monsters"]["or1"]["actionsPenalty"] == 1
    assert "Rod of Telekinesis" in s["itemsUsed"]["wizard"]
    c = camp.new_campaign()
    camp.end_quest(c, s, QUEST, "won")
    assert "Rod of Telekinesis" in c["heroes"]["wizard"]["backpack"]


def test_phantom_blade_ignores_armor_once_per_quest(rig):
    """Issue #5: Phantom Blade ignores target Armor on its first hit against an armored monster each quest."""
    from hqgm.rules import combat
    from hqgm.rules.reveal import add_monster

    s = turn_of("barbarian")
    s["heroes"]["barbarian"]["slots"]["mainHand"] = "Phantom Blade"
    add_monster(s, {"id": "ga1", "t": "gargoyle", "x": 2, "y": 14})  # Armor 3
    s["heroes"]["barbarian"].update(x=1, y=14)
    # First hit ignores Armor 3: d20=15, Power=3d6 (2 base + 1 Phantom Blade) -> 3+3+3=9 full damage
    rig(reds=(15, 3, 3, 3, 15, 3, 3, 3))
    r1 = combat.attack(s, "barbarian", "ga1", FX, quest=QUEST)
    assert r1["ignoresArmor"] is True and r1["damage"] == 9
    # Second hit in same quest does NOT ignore Armor 3: 9 - 3 = 6 damage
    s["monsters"]["ga1"]["hp"] = 14
    r2 = combat.attack(s, "barbarian", "ga1", FX, quest=QUEST)
    assert r2["ignoresArmor"] is False and r2["damage"] == 6


def test_armory_set_talisman_mode_persists_to_campaign():
    """Issue #3: toggling Arcane Talisman mode in the armory updates campaign so it survives the next action."""
    import asyncio

    from hqgm import actions
    from hqgm.rules import campaign as camp
    from hqgm.store import DocStore

    async def run():
        store = DocStore()
        c = camp.new_campaign()
        c["heroes"]["wizard"]["slots"]["accessory"] = "Arcane Talisman"
        s = turn_of("wizard")
        s["phase"] = "armory"
        camp.apply_to_state(s, QUEST, c)
        await store.set("campaign", c)
        await store.set("game/state", s)
        await store.set("zargon/quest1", QUEST)
        await actions.act(store, "set_talisman_mode", {"hero": "wizard", "mode": "power"})
        assert store.get("campaign").data["heroes"]["wizard"]["talismanMode"] == "power"
        assert store.get("game/state").data["heroes"]["wizard"]["talismanMode"] == "power"

    asyncio.run(run())
