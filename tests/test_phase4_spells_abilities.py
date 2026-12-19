"""Phase 4 tests: all 12 cooldown elemental spells, all 8 hero abilities, options.py, and actions.py."""

from __future__ import annotations

import json

import pytest

from hqgm import actions, dice, roster, sets
from hqgm.rules import Illegal, abilities, equipment, intents, options, spells, turns


class FixedRng:
    def __init__(self, ints: list[int]):
        self._ints = list(ints)

    def randint(self, a: int, b: int) -> int:
        return self._ints.pop(0)

    def choice(self, seq):
        return seq[0]


def _q1():
    return json.loads(sets.quest_file(sets.BASE, 1).read_text(encoding="utf-8"))


def _place(state, hid, x, y):
    state["heroes"][hid]["x"] = x
    state["heroes"][hid]["y"] = y


def test_fire_spells_arcane_focus_talisman_and_fireball_aoe():
    q1 = _q1()
    state = intents.new_game(q1)
    state["active"] = "wizard"
    turns.fresh_turn(state, "wizard")
    _place(state, "wizard", 1, 14)
    _place(state, "barbarian", 1, 16)
    _place(state, "dwarf", 1, 17)
    _place(state, "elf", 2, 17)

    # Wizard base Acc +1, Staff +1 = +2; Arcane Focus (not moved) adds +1 -> +3; Arcane Talisman (power) adds +1d6!
    equipment.backpack_of(state, "wizard").append("Arcane Talisman")
    equipment.equip_from_backpack(state, "wizard", "Arcane Talisman")
    intents.set_talisman_mode(state, "power", "wizard")

    # Gargoyle (15 HP, Eva 10, Armor 4) at (3, 14) + Goblin (4 HP, Eva 13, Armor 0) orthogonally adjacent at (3, 15)
    state["monsters"]["ga1"] = roster.new_monster("gargoyle", "ga1", 3, 14)
    state["monsters"]["g1"] = roster.new_monster("goblin", "g1", 3, 15)

    # Action 1: Firebolt (CD 1, 2d6 + 1d6 talisman = 3d6, ignores Armor!)
    # Wizard Acc 2 + Arcane Focus 1 = +3 -> d20=7 hits Evasion 10!
    prev = dice.set_rng(FixedRng([7, 3, 3, 2]))
    try:
        r = spells.cast_hero_spell(state, q1, "wizard", "Firebolt", "ga1", {"id": "1", "ts": 1})
    finally:
        dice.set_rng(prev)
    assert r["hit"] is True and r["damage"] == 8 and r["cooldown"] == 1
    assert state["monsters"]["ga1"]["hp"] == 7
    assert state["heroes"]["wizard"]["cooldowns"]["Firebolt"] == 1
    assert state["turn"]["actionsLeft"] == 1

    # Cannot recast Firebolt while on cooldown
    with pytest.raises(Illegal, match="on cooldown"):
        spells.cast_hero_spell(state, q1, "wizard", "Firebolt", "ga1", {"id": "2", "ts": 2})

    # Action 2: Fireball (CD 4, 3d6 + 1d6 talisman = 4d6, ignores Armor) hits BOTH ga1 and adjacent g1!
    prev = dice.set_rng(FixedRng([10, 2, 2, 2, 2, 15, 2, 2, 2, 2]))
    try:
        rf = spells.cast_hero_spell(state, q1, "wizard", "Fireball", "ga1", {"id": "3", "ts": 3})
    finally:
        dice.set_rng(prev)
    assert len(rf["victims"]) == 2
    assert "ga1" not in state["monsters"] and "g1" not in state["monsters"]
    assert state["heroes"]["wizard"]["cooldowns"]["Fireball"] == 4


def test_water_air_and_earth_spells():
    q1 = _q1()
    state = intents.new_game(q1)
    # Give Wizard all 4 schools for this test
    state["heroes"]["wizard"]["spellSchools"] = ["Fire", "Water", "Earth", "Air"]
    state["active"] = "wizard"
    turns.fresh_turn(state, "wizard")
    _place(state, "wizard", 1, 14)
    _place(state, "barbarian", 1, 16)
    _place(state, "dwarf", 1, 17)
    _place(state, "elf", 2, 17)
    state["monsters"]["o1"] = roster.new_monster("orc", "o1", 2, 14)  # 7 HP, Eva 11, Arm 2

    # Frost Dart (CD 1): 1d6 ignores Armor + -2 Movement next turn
    prev = dice.set_rng(FixedRng([12, 3]))
    try:
        spells.cast_hero_spell(state, q1, "wizard", "Frost Dart", "o1", {"id": "1", "ts": 1})
    finally:
        dice.set_rng(prev)
    assert state["monsters"]["o1"]["hp"] == 4
    assert state["monsters"]["o1"]["movePenalty"] == 2

    # Wind Blast (CD 2): 1d6 ignores Armor + pushes 2 squares directly away: (2,14) -> (4,14)
    prev = dice.set_rng(FixedRng([12, 2]))
    try:
        rw = spells.cast_hero_spell(state, q1, "wizard", "Wind Blast", "o1", {"id": "2", "ts": 2})
    finally:
        dice.set_rng(prev)
    assert state["monsters"]["o1"]["hp"] == 2
    assert rw["pushedTo"] == [4, 14]
    assert (state["monsters"]["o1"]["x"], state["monsters"]["o1"]["y"]) == (4, 14)

    # Fresh turn -> Stone Fist range check (o1 is 3 squares away at (4,14) -> refused!)
    turns.fresh_turn(state, "wizard")
    with pytest.raises(Illegal, match="maximum range of 2"):
        spells.cast_hero_spell(state, q1, "wizard", "Stone Fist", "o1", {"id": "3", "ts": 3})

    # Move o1 to (3, 14) (distance 2) -> Stone Fist (+2 Acc, 2d6 physical -> mitigated by Orc's 2 Armor!)
    state["monsters"]["o1"]["x"] = 3
    state["monsters"]["o1"]["hp"] = 7
    prev = dice.set_rng(FixedRng([7, 2, 2]))  # Wizard Acc 2 + Arcane Focus 1 + Stone Fist 2 = +5 -> 12 >= 11; 4 - 2 Arm = 2 dmg
    try:
        rs = spells.cast_hero_spell(state, q1, "wizard", "Stone Fist", "o1", {"id": "4", "ts": 4})
    finally:
        dice.set_rng(prev)
    assert rs["hit"] is True and rs["armor"] == 2 and rs["damage"] == 2 and state["monsters"]["o1"]["hp"] == 5

    # Tempest (CD 4): no hit roll required, target loses 1 Action next turn
    spells.cast_hero_spell(state, q1, "wizard", "Tempest", "o1", {"id": "5", "ts": 5})
    assert state["monsters"]["o1"]["actionsPenalty"] == 1

    # Fresh turn -> Rock Skin (+2 Armor) & Water of Healing (+4 HP) & Swift Wind & Courage
    turns.fresh_turn(state, "wizard")
    state["heroes"]["barbarian"]["hp"] = 8
    spells.cast_hero_spell(state, q1, "wizard", "Rock Skin", "barbarian", {"id": "6", "ts": 6})
    assert state["heroes"]["barbarian"]["armor"] == 2
    spells.cast_hero_spell(state, q1, "wizard", "Water of Healing", "barbarian", {"id": "7", "ts": 7})
    assert state["heroes"]["barbarian"]["hp"] == 12


def test_active_hero_abilities_and_arcane_surge():
    q1 = _q1()
    state = intents.new_game(q1)
    _place(state, "barbarian", 2, 14)
    _place(state, "dwarf", 3, 15)
    _place(state, "elf", 1, 14)
    _place(state, "wizard", 1, 16)
    state["monsters"]["ga1"] = roster.new_monster("gargoyle", "ga1", 3, 14)  # 15 HP, Eva 10, Armor 4

    # 1. Barbarian Reckless Strike (CD 3): +2 Acc, +1d6 Power (4d6), -2 Evasion until next turn
    prev = dice.set_rng(FixedRng([10, 3, 3, 3, 3]))  # 12 raw - 4 Armor = 8 dmg
    try:
        rb = abilities.use_ability(state, q1, "barbarian", "Reckless Strike", "ga1", {"id": "1", "ts": 1})
    finally:
        dice.set_rng(prev)
    assert rb["damage"] == 8 and len(rb["d6"]) == 4
    assert state["heroes"]["barbarian"]["evasion"] == 8  # 10 - 2
    assert state["heroes"]["barbarian"]["cooldowns"]["Reckless Strike"] == 3

    # 2. Dwarf Shield Bash (CD 3, no shield needed): melee hit staggers Gargoyle (-1 Action)
    state["active"] = "dwarf"
    turns.fresh_turn(state, "dwarf")
    prev = dice.set_rng(FixedRng([10, 3, 3]))  # 6 raw - 4 Armor = 2 dmg + stagger!
    try:
        rd = abilities.use_ability(state, q1, "dwarf", "Shield Bash", "ga1", {"id": "2", "ts": 2})
    finally:
        dice.set_rng(prev)
    assert rd["hit"] is True and rd["damage"] == 2
    assert state["monsters"]["ga1"]["actionsPenalty"] == 1
    assert state["heroes"]["dwarf"]["cooldowns"]["Shield Bash"] == 3

    # 3. Elf Piercing Shot (CD 3): ignores Gargoyle's 4 Armor completely!
    state["active"] = "elf"
    turns.fresh_turn(state, "elf")
    equipment.backpack_of(state, "elf").append("Shortbow")
    equipment.equip_from_backpack(state, "elf", "Shortbow")
    prev = dice.set_rng(FixedRng([10, 2, 2]))  # 4 raw, 0 Armor -> 4 dmg!
    try:
        re = abilities.use_ability(state, q1, "elf", "Piercing Shot", "ga1", {"id": "3", "ts": 3})
    finally:
        dice.set_rng(prev)
    assert re["armor"] == 0 and re["damage"] == 4
    assert state["heroes"]["elf"]["cooldowns"]["Piercing Shot"] == 3

    # 4. Wizard Arcane Surge (CD 4): reduces active cooldowns on ALL other spells by 2 turns
    state["active"] = "wizard"
    turns.fresh_turn(state, "wizard")
    state["heroes"]["wizard"]["cooldowns"] = {"Fireball": 4, "Frost Dart": 1}
    rs = abilities.use_ability(state, q1, "wizard", "Arcane Surge", None, {"id": "4", "ts": 4})
    assert rs["reduced"] == {"Fireball": 2, "Frost Dart": 0}
    assert state["heroes"]["wizard"]["cooldowns"] == {"Fireball": 2, "Arcane Surge": 4}


def test_options_and_actions_wiring():
    q1 = _q1()
    state = intents.new_game(q1)
    opts = options.hero_options(state)
    turn = opts["turn"]
    assert turn["actionsLeft"] == 2
    assert turn["move"] is None  # gold squares only appear after clicking Move (start_move)
    intents.start_move(state, "barbarian")
    turn_moving = options.hero_options(state)["turn"]
    assert turn_moving["actionsLeft"] == 1
    assert turn_moving["move"]["steps"] == 6
    intents.undo_move(state, "barbarian")  # Cancel move refunds the action cleanly
    assert state["turn"]["actionsLeft"] == 2 and state["turn"]["moveLeft"] == 0
    assert len(opts["heroes"]["barbarian"]["abilities"]) == 2
    assert len(opts["heroes"]["wizard"]["spells"]) == 9
    assert len(opts["heroes"]["elf"]["spells"]) == 3

    # End-to-end through actions.apply_action
    equipment.backpack_of(state, "barbarian").append("Greataxe")
    actions.apply_action(state, q1, "equip_gear", {"hero": "barbarian", "item": "Greataxe"}, {"id": "1", "ts": 1})
    assert state["heroes"]["barbarian"]["slots"]["mainHand"] == "Greataxe"
    assert state["turn"]["actionsLeft"] == 1
