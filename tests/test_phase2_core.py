"""Phase 2 tests: 2-action economy, fixed movement, 4-slot additive gear, consumables, traps, and searches."""

from __future__ import annotations

import json

import pytest

from hqgm import deck, dice, sets
from hqgm.rules import Illegal, after_change, campaign, effects, equipment, figures, intents, items, search, traps, turns


class FixedRng:
    def __init__(self, ints: list[int]):
        self._ints = list(ints)

    def randint(self, a: int, b: int) -> int:
        return self._ints.pop(0)

    def choice(self, seq):
        return seq[0]


def _q1():
    return json.loads(sets.quest_file(sets.BASE, 1).read_text(encoding="utf-8"))


def test_new_game_stats_and_two_action_fixed_movement():
    q1 = _q1()
    state = intents.new_game(q1)
    b = state["heroes"]["barbarian"]
    # Barbarian base (14 HP, Move 6, Acc +2, Power 2d6, Eva 10, Armor 0) + Shortsword (+1 Acc, +1d6 Power)
    assert (b["hp"], b["maxHp"], b["movement"]) == (14, 14, 6)
    assert (b["accuracy"], b["power"], b["evasion"], b["armor"]) == (3, 3, 10, 0)
    assert state["turn"]["actionsLeft"] == 2

    # Move action 1: fixed 6 squares (no dice roll)
    steps = intents.start_move(state, "barbarian")
    assert steps == 6
    assert state["turn"]["actionsLeft"] == 1
    assert state["turn"]["moveLeft"] == 6

    # Repeat Move as action 2 (Move + Move is legal!)
    steps2 = intents.start_move(state, "barbarian")
    assert steps2 == 6
    assert state["turn"]["actionsLeft"] == 0

    # 3rd action refused
    with pytest.raises(Illegal, match="no Actions left"):
        intents.start_move(state, "barbarian")


def test_swift_wind_doubles_fixed_movement_and_nimble_step_uses_free_steps():
    q1 = _q1()
    state = intents.new_game(q1)
    # Give Barbarian Swift Wind effect
    effects.add(state["heroes"]["barbarian"], "moveMult", "Swift Wind", mult=2)
    assert intents.start_move(state, "barbarian") == 12
    assert not effects.has(state["heroes"]["barbarian"], "moveMult")

    # Free steps from Nimble Step move without spending an Action
    state2 = intents.new_game(q1)
    state2["turn"]["freeSteps"] = 2
    bx, by = state2["heroes"]["barbarian"]["x"], state2["heroes"]["barbarian"]["y"]
    intents.step(state2, q1, [bx, by + 1], "barbarian")
    assert state2["turn"]["actionsLeft"] == 2
    assert state2["turn"]["freeSteps"] == 1
    assert state2["turn"]["movedThisTurn"] is True


def test_four_slot_additive_gear_and_two_handed_swaps():
    q1 = _q1()
    state = intents.new_game(q1)
    d = state["heroes"]["dwarf"]
    # Dwarf base (12 HP, Move 5, Acc +2, Power 1d6, Eva 10, Armor 1) + Shortsword (+1 Acc, +1d6 Power)
    assert (d["movement"], d["accuracy"], d["power"], d["evasion"], d["armor"]) == (5, 3, 2, 10, 1)

    state["active"] = "dwarf"
    turns.fresh_turn(state, "dwarf")
    equipment.backpack_of(state, "dwarf").extend(["Tower Shield", "Plate Mail", "Greataxe"])

    # Action 1: Equip Tower Shield (+2 Eva, +1 Armor, -1 Move)
    intents.equip_gear(state, "Tower Shield", "dwarf")
    assert state["turn"]["actionsLeft"] == 1
    assert (d["movement"], d["evasion"], d["armor"]) == (4, 12, 2)
    assert d["slots"]["offHand"] == "Tower Shield"

    # Action 2: Equip Greataxe (2-Hand) -> displaces Shortsword AND Tower Shield to Backpack!
    intents.equip_gear(state, "Greataxe", "dwarf")
    assert state["turn"]["actionsLeft"] == 0
    assert d["slots"]["mainHand"] == "Greataxe"
    assert d["slots"]["offHand"] is None
    assert "Shortsword" in equipment.backpack_of(state, "dwarf")
    assert "Tower Shield" in equipment.backpack_of(state, "dwarf")
    # Dwarf base + Greataxe (+0 Acc, +3d6 Power)
    assert (d["movement"], d["accuracy"], d["power"], d["evasion"], d["armor"]) == (5, 2, 4, 10, 1)

    # Next turn: Equip Plate Mail (-1 Eva, +3 Armor, -1 Move)
    turns.fresh_turn(state, "dwarf")
    intents.equip_gear(state, "Plate Mail", "dwarf")
    assert (d["movement"], d["evasion"], d["armor"]) == (4, 9, 4)


def test_arcane_talisman_toggle_and_wizard_restrictions():
    q1 = _q1()
    state = intents.new_game(q1)
    state["active"] = "wizard"
    turns.fresh_turn(state, "wizard")
    equipment.backpack_of(state, "wizard").extend(["Arcane Talisman", "Plate Mail"])

    with pytest.raises(Illegal, match="may not use"):
        intents.equip_gear(state, "Plate Mail", "wizard")

    intents.equip_gear(state, "Arcane Talisman", "wizard")
    assert equipment.talisman_bonus(state["heroes"]["wizard"]) == (1, 0)
    intents.set_talisman_mode(state, "power", "wizard")
    assert equipment.talisman_bonus(state["heroes"]["wizard"]) == (0, 1)


def test_cooldown_tick_and_out_of_combat_los_reset():
    q1 = _q1()
    state = intents.new_game(q1)
    # Place a monster in LoS of Barbarian (same room as stairs)
    bx, by = state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"]
    state["monsters"]["g1"] = {
        "id": "g1", "t": "goblin", "x": bx + 2, "y": by, "hp": 4, "maxHp": 4,
        "movement": 8, "accuracy": 2, "power": 1, "evasion": 13, "armor": 0,
    }
    state["heroes"]["wizard"]["cooldowns"] = {"Fireball": 4, "Firebolt": 1}
    state["heroes"]["elf"]["thrownWeapons"] = ["Dagger"]

    # While goblin is in LoS of Barbarian, out-of-combat reset must NOT fire
    assert turns.reset_out_of_combat(state, q1) is False
    assert state["heroes"]["wizard"]["cooldowns"] == {"Fireball": 4, "Firebolt": 1}
    assert state["heroes"]["elf"]["thrownWeapons"] == ["Dagger"]

    # Turn start ticks Wizard cooldowns down by 1
    ready = turns.tick_cooldowns(state, "wizard")
    assert ready == ["Firebolt"]
    assert state["heroes"]["wizard"]["cooldowns"] == {"Fireball": 3}

    # Remove goblin -> party has no monsters in LoS -> after_change resets all cooldowns & recovers Dagger
    del state["monsters"]["g1"]
    after_change.after_change(state, q1, {"id": "1", "ts": 1})
    assert state["heroes"]["wizard"]["cooldowns"] == {}
    assert state["heroes"]["elf"]["thrownWeapons"] == []


def test_los_allies_do_not_block_enemies_do():
    q1 = _q1()
    state = intents.new_game(q1)
    # Put Barbarian (1,14), Elf (2,14), Goblin (3,14), Orc (4,14) in a straight line inside starting room
    state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"] = 1, 14
    state["heroes"]["elf"]["x"], state["heroes"]["elf"]["y"] = 2, 14
    state["heroes"]["dwarf"]["x"], state["heroes"]["dwarf"]["y"] = 1, 15
    state["heroes"]["wizard"]["x"], state["heroes"]["wizard"]["y"] = 2, 15
    state["monsters"]["g1"] = {"id": "g1", "t": "goblin", "x": 3, "y": 14, "hp": 4, "maxHp": 4}
    state["monsters"]["o1"] = {"id": "o1", "t": "orc", "x": 4, "y": 14, "hp": 7, "maxHp": 7}

    # Barbarian CAN see Goblin through friendly Elf
    assert figures.can_see(state, q1, (1, 14), (3, 14), viewer_side="hero") is True
    # Barbarian CANNOT see Orc behind opposing Goblin
    assert figures.can_see(state, q1, (1, 14), (4, 14), viewer_side="hero") is False


def test_consumables_action_costs_and_0hp_emergency_heal():
    q1 = _q1()
    state = intents.new_game(q1)
    b = state["heroes"]["barbarian"]
    equipment.backpack_of(state, "barbarian").extend([
        "Potion of Defense", "Potion of Strength", "Heroic Brew", "Potion of Healing", "Potion of Healing",
    ])

    # Free potions cost 0 Actions
    items.use_item(state, q1, "barbarian", "Potion of Defense", None, 1, 100)
    assert state["turn"]["actionsLeft"] == 2
    assert (b["evasion"], b["armor"]) == (12, 1)

    items.use_item(state, q1, "barbarian", "Potion of Strength", None, 2, 101)
    assert state["turn"]["actionsLeft"] == 2
    assert effects.has(b, "powerBonus")

    items.use_item(state, q1, "barbarian", "Heroic Brew", None, 3, 102)
    assert state["turn"]["actionsLeft"] == 2
    assert state["turn"]["freeAttacks"] == 1

    # Potion of Healing on turn costs 1 Action and restores flat 4 HP
    b["hp"] = 8
    items.use_item(state, q1, "barbarian", "Potion of Healing", None, 4, 103)
    assert b["hp"] == 12
    assert state["turn"]["actionsLeft"] == 1

    # Emergency Potion of Healing at 0 HP revives hero with 4 HP (even off-turn)
    effects.damage_hero(state, "barbarian", 12, "Test blow")
    assert b["hp"] == 0 and b["alive"] is False
    items.use_item(state, q1, "barbarian", "Potion of Healing", None, 5, 104)
    assert b["hp"] == 4 and b["alive"] is True


def test_traps_d6_jump_and_disarm_rules():
    q1 = _q1()
    # Add a pit trap in the starting room at (3, 14)
    q1["traps"] = [{"x": 3, "y": 14, "kind": "pit"}]
    state = intents.new_game(q1)
    state["traps"] = {"3,14": {"x": 3, "y": 14, "kind": "pit", "sprung": False}}

    # Position Barbarian at (2, 14) with 6 moveLeft -> jump (3,14) to (4,14)
    state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"] = 2, 14
    state["heroes"]["dwarf"]["x"], state["heroes"]["dwarf"]["y"] = 1, 15
    state["heroes"]["elf"]["x"], state["heroes"]["elf"]["y"] = 2, 15
    state["heroes"]["wizard"]["x"], state["heroes"]["wizard"]["y"] = 1, 14
    intents.start_move(state, "barbarian")

    prev = dice.set_rng(FixedRng([2]))  # 2-6 clears!
    try:
        res = traps.jump(state, q1, [3, 14], [4, 14], "barbarian")
    finally:
        dice.set_rng(prev)
    assert res["jumped"] is True
    assert (state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"]) == (4, 14)
    assert state["turn"]["moveLeft"] == 4

    # Dwarf disarms on 2-6 without Toolkit (1 Action); Toolkit hero disarms on 4-6 (fails on 3)
    state["active"] = "dwarf"
    turns.fresh_turn(state, "dwarf")
    state["heroes"]["dwarf"]["x"], state["heroes"]["dwarf"]["y"] = 3, 15
    prev = dice.set_rng(FixedRng([2]))
    try:
        dres = traps.disarm(state, q1, [3, 14], "dwarf")
    finally:
        dice.set_rng(prev)
    assert dres["disarmed"] is True
    assert state["turn"]["actionsLeft"] == 1
    assert "3,14" in state["trapsGone"]

    # Toolkit failure on 3 triggers trap
    q1["traps"] = [{"x": 3, "y": 14, "kind": "pit"}]
    state["trapsGone"] = []
    state["traps"] = {"3,14": {"x": 3, "y": 14, "kind": "pit", "sprung": False}}
    state["active"] = "elf"
    turns.fresh_turn(state, "elf")
    state["heroes"]["elf"]["x"], state["heroes"]["elf"]["y"] = 3, 15
    state["heroes"]["dwarf"]["x"], state["heroes"]["dwarf"]["y"] = 1, 15
    equipment.backpack_of(state, "elf").append("Toolkit")
    prev = dice.set_rng(FixedRng([3]))  # Toolkit needs 4-6 -> fails!
    try:
        eres = traps.disarm(state, q1, [3, 14], "elf")
    finally:
        dice.set_rng(prev)
    assert eres["disarmed"] is False
    assert state["heroes"]["elf"]["hp"] == 9  # took 1 pit damage
    assert state["turn"]["actionsLeft"] == 1  # still has 2nd action!


def test_treasure_search_once_per_room_and_armory_campaign_flow():
    q1 = _q1()
    state = intents.new_game(q1)
    d = deck.new_deck(1)
    # Deterministic gold draw ("Gold Coins (15)" is first in pool)
    prev = dice.set_rng(FixedRng([]))
    try:
        intents.request(state, "treasure", "barbarian", quest=q1)
        res, _ = search.resolve_now(state, q1, d, 1, 100, {"id": "1", "ts": 100})
    finally:
        dice.set_rng(prev)
    assert res["kind"] == "treasure"
    assert res["card"] == "Gold Coins (15)"
    assert state["heroes"]["barbarian"]["gold"] == 15
    assert state["turn"]["actionsLeft"] == 1

    # Elf enters same room and tries to search again -> refused (once per room by party!)
    state["active"] = "elf"
    turns.fresh_turn(state, "elf")
    with pytest.raises(Illegal, match="already been searched"):
        intents.request(state, "treasure", "elf", quest=q1)

    # Campaign Armory buy + equip + spell school selection
    camp = campaign.new_campaign()
    camp["heroes"]["barbarian"]["gold"] = 500
    campaign.buy(camp, "barbarian", "Greataxe")
    assert "Greataxe" in camp["heroes"]["barbarian"]["backpack"]  # mainHand already has Shortsword
    campaign.equip(camp, "barbarian", "Greataxe")
    assert camp["heroes"]["barbarian"]["slots"]["mainHand"] == "Greataxe"
    assert "Shortsword" in camp["heroes"]["barbarian"]["backpack"]
    assert camp["heroes"]["barbarian"]["gold"] == 100

    campaign.set_spell_schools(camp, "elf", ["Fire"])
    assert camp["heroes"]["elf"]["spellSchools"] == ["Fire"]
    with pytest.raises(Illegal, match="choose 3"):
        campaign.set_spell_schools(camp, "wizard", ["Fire", "Water"])
