"""Phase 1 verification tests: dice, GDD v1.4 hero/monster/card catalogs, deck, and quest loading."""

from __future__ import annotations

import json
import random

from hqgm import cards, deck, dice, quests, roster, sets
from hqgm.rules import reveal
from hqgm.rules.schema import GameState


def test_polyhedral_dice_and_set_rng():
    prev = dice.set_rng(random.Random(42))
    try:
        d20s = [dice.roll_d20() for _ in range(50)]
        d6s = dice.roll_d6(20)
    finally:
        dice.set_rng(prev)
    assert all(1 <= v <= 20 for v in d20s)
    assert len(d6s) == 20 and all(1 <= v <= 6 for v in d6s)
    assert dice.roll_d6(0) == []


def test_hero_archetypes_match_gdd():
    expected = {
        "barbarian": {"hp": 14, "movement": 6, "accuracy": 2, "power": 2, "evasion": 10, "armor": 0},
        "dwarf": {"hp": 12, "movement": 5, "accuracy": 2, "power": 1, "evasion": 10, "armor": 1},
        "elf": {"hp": 10, "movement": 7, "accuracy": 3, "power": 1, "evasion": 12, "armor": 0},
        "wizard": {"hp": 8, "movement": 6, "accuracy": 1, "power": 1, "evasion": 11, "armor": 0},
    }
    assert roster.default_party() == ["barbarian", "dwarf", "elf", "wizard"]
    for hid, stats in expected.items():
        assert roster.hero_base_stats(hid) == stats
        assert len(roster.hero_abilities(hid)) == 2
    assert roster.hero_starting_gear("barbarian") == {"mainHand": "Shortsword"}
    assert roster.hero_starting_gear("wizard") == {"mainHand": "Staff"}
    assert roster.spell_school_count("wizard") == 3
    assert roster.spell_school_count("elf") == 1
    assert roster.spell_school_count("barbarian") == 0
    assert roster.has_ability("dwarf", "Dungeon Delver")
    assert roster.has_ability("dwarf", "disarm")


def test_monsters_match_gdd():
    expected = {
        "goblin": {"hp": 4, "movement": 8, "accuracy": 2, "power": 1, "evasion": 13, "armor": 0},
        "skeleton": {"hp": 4, "movement": 6, "accuracy": 1, "power": 2, "evasion": 10, "armor": 1},
        "zombie": {"hp": 6, "movement": 4, "accuracy": 0, "power": 2, "evasion": 8, "armor": 1},
        "orc": {"hp": 7, "movement": 6, "accuracy": 2, "power": 2, "evasion": 11, "armor": 2},
        "abomination": {"hp": 9, "movement": 6, "accuracy": 3, "power": 3, "evasion": 11, "armor": 2},
        "mummy": {"hp": 9, "movement": 4, "accuracy": 2, "power": 3, "evasion": 9, "armor": 2},
        "dread_warrior": {"hp": 11, "movement": 6, "accuracy": 3, "power": 3, "evasion": 11, "armor": 3},
        "gargoyle": {"hp": 15, "movement": 6, "accuracy": 4, "power": 4, "evasion": 10, "armor": 4},
    }
    for kind, stats in expected.items():
        assert roster.monster_stats(kind) == stats
    assert roster.is_monster_type("dread_sorcerer")


def test_treasure_deck_is_24_cards_with_variant_gold():
    full = deck.full_deck()
    assert sum(full.values()) == 24
    assert full["Gold Coins (15)"] == 2
    assert full["Gold Coins (25)"] == 2
    assert full["Gem"] == 2
    assert full["Jewels"] == 2
    assert full["Potion of Healing"] == 3
    assert full["Heroic Brew"] == 1
    assert full["Potion of Strength"] == 1
    assert full["Potion of Defense"] == 1
    assert full["Wandering Monster"] == 6
    assert full["Hazard! (arrow)"] == 2
    assert full["Hazard! (pit)"] == 2
    assert cards.treasure_gold("Gold Coins (15)") == 15
    assert cards.treasure_gold("Gold Coins (25)") == 25
    assert cards.treasure_gold("Gem") == 50
    assert cards.treasure_gold("Jewels") == 50
    assert deck.returns_to_deck("Wandering Monster") is True
    assert deck.returns_to_deck("Hazard! (pit)") is True
    assert deck.returns_to_deck("Gold Coins (15)") is False


def test_spells_abilities_and_armory_catalog():
    spells = cards.all_cards()["spells"]
    assert len(spells) == 12
    schools = {s["school"] for s in spells}
    assert schools == {"Fire", "Water", "Earth", "Air"}
    assert all(isinstance(s["cooldown"], int) and s["cooldown"] >= 1 for s in spells)

    abilities = cards.all_cards()["abilities"]
    assert len(abilities) == 8
    for hid in ("barbarian", "dwarf", "elf", "wizard"):
        ab = cards.abilities_for(hid)
        assert len(ab) == 2
        assert sorted(a["cooldown"] for a in ab)[0] == 0

    greataxe = cards.find("Greataxe", "armory")
    assert greataxe and greataxe["cost"] == 400 and greataxe["power"] == 3 and greataxe["twoHanded"] is True
    plate = cards.find("Plate Mail", "armory")
    assert plate and plate["cost"] == 750 and plate["armor"] == 3 and plate["evasion"] == -1 and plate["movement"] == -1
    talisman = cards.find("Arcane Talisman", "armory")
    assert talisman and talisman["cost"] == 500 and talisman["slot"] == "accessory" and talisman["spellBonusToggle"] is True


def test_all_14_quests_validate_and_reveal_gdd_monsters():
    for n in range(1, 15):
        p = sets.quest_file(sets.BASE, n)
        q = json.loads(p.read_text(encoding="utf-8"))
        problems = quests.validate(q)
        assert problems == [], f"Quest {n} failed validation: {problems}"

    q1 = json.loads(sets.quest_file(sets.BASE, 1).read_text(encoding="utf-8"))
    state: GameState = {"monsters": {}, "seenM": []}
    tomb_guardian = next(m for m in q1["monsters"] if m["id"] == "mu1")
    verag = next(m for m in q1["monsters"] if m["id"] == "ga1")
    reveal.add_monster(state, tomb_guardian)
    reveal.add_monster(state, verag)
    assert state["monsters"]["mu1"]["hp"] == 9
    assert state["monsters"]["mu1"]["power"] == 4  # boss override (+1 over base Mummy 3)
    assert state["monsters"]["ga1"]["hp"] == 15
    assert state["monsters"]["ga1"]["armor"] == 4
