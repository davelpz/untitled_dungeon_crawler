"""Phase 3 tests: d20+d6 combat loop, passive Evasion/Armor, Cleave/Nimble Step, and 2-action monster turns."""

from __future__ import annotations

import json

import pytest

from hqgm import dice, roster, sets
from hqgm.rules import Illegal, after_change, combat, effects, equipment, intents, items, tactics, turns, zargon


class FixedRng:
    def __init__(self, ints: list[int]):
        self._ints = list(ints)

    def randint(self, a: int, b: int) -> int:
        return self._ints.pop(0)

    def choice(self, seq):
        return seq[0]


def _q1():
    return json.loads(sets.quest_file(sets.BASE, 1).read_text(encoding="utf-8"))


def _place_hero(state, hid, x, y):
    state["heroes"][hid]["x"] = x
    state["heroes"][hid]["y"] = y


def test_resolve_strike_hit_miss_min1_and_nat20_crit():
    # Miss: 7 + 2 = 9 < 10
    prev = dice.set_rng(FixedRng([7]))
    try:
        r = combat.resolve_strike(accuracy=2, power=2, evasion=10, armor=2)
    finally:
        dice.set_rng(prev)
    assert r["hit"] is False and r["damage"] == 0 and r["d6"] == []

    # Exact hit + min 1 damage when Armor >= d6 sum: 8 + 2 = 10 >= 10; 2d6=[1,1]=2 - 4 Armor -> 1 dmg
    prev = dice.set_rng(FixedRng([8, 1, 1]))
    try:
        r = combat.resolve_strike(accuracy=2, power=2, evasion=10, armor=4)
    finally:
        dice.set_rng(prev)
    assert r["hit"] is True and r["crit"] is False and r["rawDamage"] == 2 and r["damage"] == 1

    # Nat 20 always hits even vs Evasion 99, AND bypasses Armor completely!
    prev = dice.set_rng(FixedRng([20, 4, 5]))
    try:
        r = combat.resolve_strike(accuracy=0, power=2, evasion=99, armor=4)
    finally:
        dice.set_rng(prev)
    assert r["hit"] is True and r["crit"] is True and r["armor"] == 0 and r["damage"] == 9


def test_hero_repeat_attacks_heroic_brew_and_cleave():
    q1 = _q1()
    state = intents.new_game(q1)
    # Barbarian (Acc +3, Power 3d6 with Shortsword) at (2, 14) next to two Goblins (4 HP, Eva 13, Arm 0)
    _place_hero(state, "barbarian", 2, 14)
    state["monsters"]["g1"] = roster.new_monster("goblin", "g1", 3, 14)
    state["monsters"]["g2"] = roster.new_monster("goblin", "g2", 2, 15)
    state["monsters"]["o1"] = roster.new_monster("orc", "o1", 1, 14)
    _place_hero(state, "dwarf", 1, 16)
    _place_hero(state, "elf", 2, 16)
    _place_hero(state, "wizard", 3, 16)

    # Action 1: Barbarian kills g1 -> triggers Cleave (+1 free melee attack!)
    prev = dice.set_rng(FixedRng([10, 2, 2, 2]))  # 10+3=13 >= 13; 6 dmg kills 4 HP goblin
    try:
        r1 = combat.attack(state, "barbarian", "g1", {"id": "1", "ts": 1}, quest=q1)
    finally:
        dice.set_rng(prev)
    assert r1["killed"] is True
    assert state["turn"]["actionsLeft"] == 1
    assert state["turn"]["freeAttacks"] == 1  # Cleave!

    # Free Cleave attack kills g2 (does NOT trigger Cleave a second time in the same turn)
    prev = dice.set_rng(FixedRng([10, 2, 2, 1]))  # 5 dmg kills g2
    try:
        r2 = combat.attack(state, "barbarian", "g2", {"id": "2", "ts": 2}, quest=q1)
    finally:
        dice.set_rng(prev)
    assert r2["killed"] is True
    assert state["turn"]["actionsLeft"] == 1  # still has 2nd Action!
    assert state["turn"]["freeAttacks"] == 0

    # Drink Heroic Brew (free) + Potion of Strength (free) -> Action 2 + Heroic Brew free attack = 2 more attacks!
    equipment.backpack_of(state, "barbarian").extend(["Heroic Brew", "Potion of Strength"])
    items.use_item(state, q1, "barbarian", "Heroic Brew", None, 3, 3)
    items.use_item(state, q1, "barbarian", "Potion of Strength", None, 4, 4)
    assert state["turn"]["actionsLeft"] == 1 and state["turn"]["freeAttacks"] == 1

    # Attack o1 (Orc: 7 HP, Eva 11, Arm 2) using Potion of Strength (+2d6 -> 5d6!)
    prev = dice.set_rng(FixedRng([10, 1, 1, 1, 1, 1]))  # 5 raw - 2 armor = 3 dmg (4 HP left)
    try:
        r3 = combat.attack(state, "barbarian", "o1", {"id": "5", "ts": 5}, quest=q1)
    finally:
        dice.set_rng(prev)
    assert len(r3["d6"]) == 5 and r3["damage"] == 3 and state["monsters"]["o1"]["hp"] == 4
    assert state["turn"]["freeAttacks"] == 0 and state["turn"]["actionsLeft"] == 1  # spent Heroic Brew freeAttack first

    # Action 2: attack o1 again (back to 3d6)
    prev = dice.set_rng(FixedRng([10, 3, 3, 2]))  # 8 raw - 2 armor = 6 dmg -> kills Orc!
    try:
        r4 = combat.attack(state, "barbarian", "o1", {"id": "6", "ts": 6}, quest=q1)
    finally:
        dice.set_rng(prev)
    assert r4["killed"] is True and state["turn"]["actionsLeft"] == 0


def test_elf_nimble_step_and_thrown_dagger_recovery():
    q1 = _q1()
    state = intents.new_game(q1)
    state["active"] = "elf"
    turns.fresh_turn(state, "elf")
    _place_hero(state, "elf", 1, 14)
    _place_hero(state, "barbarian", 1, 15)
    _place_hero(state, "dwarf", 2, 15)
    _place_hero(state, "wizard", 2, 16)
    equipment.backpack_of(state, "elf").append("Dagger")
    intents.equip_gear(state, "Dagger", "elf")  # Action 1
    assert state["turn"]["actionsLeft"] == 1

    # Place goblin 3 squares away in same room -> throw Dagger (Action 2) -> triggers Nimble Step (2 free steps)
    state["monsters"]["g1"] = roster.new_monster("goblin", "g1", 4, 14)
    prev = dice.set_rng(FixedRng([10, 5]))  # Elf Acc 3 + Dagger +2 = +5 -> 15 >= 13; 1d6=5 kills 4 HP goblin
    try:
        res = combat.attack(state, "elf", "g1", {"id": "1", "ts": 1}, quest=q1)
    finally:
        dice.set_rng(prev)
    assert res["ranged"] is True and res["killed"] is True
    assert "Dagger" in state["heroes"]["elf"]["thrownWeapons"]
    assert state["turn"]["freeSteps"] == 2

    # Elf can spend Nimble Step free steps even with 0 Actions left!
    intents.step(state, q1, [2, 14], "elf")
    assert state["turn"]["freeSteps"] == 1
    assert (state["heroes"]["elf"]["x"], state["heroes"]["elf"]["y"]) == (2, 14)

    # Out-of-combat LoS reset auto-recovers thrown Dagger!
    after_change.after_change(state, q1, {"id": "2", "ts": 2})
    assert state["heroes"]["elf"]["thrownWeapons"] == []


def test_monster_turn_two_actions_stagger_and_passive_defense():
    q1 = _q1()
    state = intents.new_game(q1)
    _place_hero(state, "barbarian", 1, 14)
    _place_hero(state, "dwarf", 1, 15)
    _place_hero(state, "elf", 2, 15)
    _place_hero(state, "wizard", 2, 16)
    state["phase"] = "zargon"
    state["active"] = None
    state["monsters"]["o1"] = roster.new_monster("orc", "o1", 4, 14)  # Move 6, Acc +2, Power 2d6

    # Staggered Orc (1 Action): Move + Attack MUST be refused
    state["monsters"]["o1"]["actionsPenalty"] = 1
    with pytest.raises(Illegal, match="staggered"):
        zargon.zargon_turn(state, q1, [{"monster": "o1", "to": [2, 14], "attack": "barbarian"}], "", {"id": "1", "ts": 1})

    # Staggered Orc MAY Move only (1 Action) -> penalty clears at end of GM turn
    out = zargon.zargon_turn(state, q1, [{"monster": "o1", "to": [2, 14]}], "", {"id": "2", "ts": 2})
    assert out["defensesWaiting"] == []
    assert (state["monsters"]["o1"]["x"], state["monsters"]["o1"]["y"]) == (2, 14)
    assert "actionsPenalty" not in state["monsters"]["o1"]

    # Next GM turn: Orc attacks Barbarian immediately (passive Evasion 10, Armor 0) + retreats via afterTo!
    state["phase"] = "zargon"
    state["zargonDone"] = False
    prev = dice.set_rng(FixedRng([10, 3, 4]))  # 10+2=12 >= 10 -> 7 dmg immediately!
    try:
        out2 = zargon.zargon_turn(
            state, q1,
            [{"monster": "o1", "attack": "barbarian", "afterTo": [4, 14]}],
            "", {"id": "3", "ts": 3},
        )
    finally:
        dice.set_rng(prev)
    assert out2["defensesWaiting"] == []
    assert state["pending"] == []
    assert state["heroes"]["barbarian"]["hp"] == 7  # 14 - 7 = 7
    assert (state["monsters"]["o1"]["x"], state["monsters"]["o1"]["y"]) == (4, 14)
    assert out2["nextRoundStarted"] is True


def test_tactics_auto_gm_double_move_and_stagger():
    q1 = _q1()
    state = intents.new_game(q1)
    # Place Barbarian and Zombie along the west corridor (x=0, y=10..17 -> 7 squares apart, straight line)
    _place_hero(state, "barbarian", 0, 17)
    _place_hero(state, "dwarf", 1, 15)
    _place_hero(state, "elf", 2, 15)
    _place_hero(state, "wizard", 2, 16)
    state["seenCells"] = [f"0,{y}" for y in range(10, 18)]
    state["monsters"]["z1"] = roster.new_monster("zombie", "z1", 0, 10)  # Zombie Movement 4; dist = 7!
    state["phase"] = "zargon"
    state["active"] = None

    # Normal Zombie (2 Actions, Move 4 -> Move + Move up to 8 steps!) closes all 6 steps to (0, 16)!
    out = tactics.play_turn(state, q1, {"id": "1", "ts": 1})
    assert out["results"][0]["steps"] == 6
    assert (state["monsters"]["z1"]["x"], state["monsters"]["z1"]["y"]) == (0, 16)
    assert out["nextRoundStarted"] is True


def test_combat_log_includes_individual_d6_roll_breakdown():
    assert dice.format_roll([3, 2]) == "5(3+2)"
    assert dice.format_roll([4, 2, 5]) == "11(4+2+5)"
    assert dice.format_roll([4]) == "4"

    q1 = _q1()
    state = intents.new_game(q1)
    _place_hero(state, "dwarf", 2, 14)  # Dwarf w/ Shortsword has 2d6 Power
    state["active"] = "dwarf"
    state["turn"]["hero"] = "dwarf"
    state["monsters"]["o1"] = roster.new_monster("orc", "o1", 3, 14)

    prev = dice.set_rng(FixedRng([15, 3, 2]))  # d20=15 (hit), 2d6=[3, 2] -> 5(3+2)
    try:
        combat.attack(state, "dwarf", "o1", {"id": "1", "ts": 1}, quest=q1)
    finally:
        dice.set_rng(prev)
    assert "Hit for 5(3+2)" in state["log"][-1]["m"]


def test_monster_attack_log_is_chronological_and_not_duplicated():
    q1 = _q1()
    state = intents.new_game(q1)
    _place_hero(state, "wizard", 2, 14)
    effects.add(state["heroes"]["wizard"], "rockSkin", "Rock Skin", n=2)
    equipment.sync_stats("wizard", state["heroes"]["wizard"])
    state["monsters"]["o1"] = roster.new_monster("orc", "o1", 3, 14)
    state["phase"] = "zargon"
    state["active"] = None
    before_len = len(state["log"])

    prev = dice.set_rng(FixedRng([15, 3, 2]))  # d20=15 (hit), 2d6=[3, 2] -> 5(3+2) - 2 Armor = 3 dmg
    try:
        zargon.zargon_turn(
            state, q1,
            [{"monster": "o1", "attack": "wizard"}],
            "The Orc charges!", {"id": "1", "ts": 1},
        )
    finally:
        dice.set_rng(prev)

    new_lines = [entry["m"] for entry in state["log"][before_len:]]
    assert not any("Orc's attack:" in m for m in new_lines)
    idx_narr = next(i for i, m in enumerate(new_lines) if m == "The Orc charges!")
    idx_atk = next(i for i, m in enumerate(new_lines) if "Orc attacks the Wizard:" in m and "Hit for 5(3+2)" in m)
    idx_rs = next(i for i, m in enumerate(new_lines) if "Rock Skin crumbles" in m)
    assert idx_narr < idx_atk < idx_rs
