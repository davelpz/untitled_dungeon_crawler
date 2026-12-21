"""Unit tests for equipped v1.4 artifacts, armory gear, and spell/talisman actions (issue #18)."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, FixedRng, orc, turn_of

from hqgm import actions, dice
from hqgm.rules import Illegal, combat, equipment, spells
from hqgm.store import DocStore


def _equip_slot(state: dict, hid: str, slot: str, item: str) -> None:
    h = state["heroes"][hid]
    h["slots"][slot] = item
    equipment.sync_stats(hid, h)


def test_spell_ring_reduces_spell_cooldowns_with_min_one(rig):
    rig(reds=(18, 4, 4, 4, 18, 3, 3))
    s = turn_of("wizard", orc("or9", 4, 17, hp=30))
    _equip_slot(s, "wizard", "accessory", "Spell Ring")
    # Fireball normally has 4T cooldown -> Spell Ring reduces to 3T.
    spells.cast_hero_spell(s, QUEST, "wizard", "Fireball", "or9", FX)
    assert s["heroes"]["wizard"]["cooldowns"]["Fireball"] == 3
    # Firebolt normally has 1T cooldown -> min 1T.
    spells.cast_hero_spell(s, QUEST, "wizard", "Firebolt", "or9", FX)
    assert s["heroes"]["wizard"]["cooldowns"]["Firebolt"] == 1


def test_ring_of_fortitude_adds_two_max_hp_and_reverts_on_unequip():
    s = turn_of("dwarf")
    d = s["heroes"]["dwarf"]
    base_hp = d["maxHp"]
    s.setdefault("items", {})["dwarf"] = ["Ring of Fortitude"]
    equipment.equip_from_backpack(s, "dwarf", "Ring of Fortitude")
    assert d["maxHp"] == base_hp + 2 and d["hp"] == base_hp + 2

    equipment.unequip_slot(s, "dwarf", "accessory")
    assert d["maxHp"] == base_hp and d["hp"] == base_hp


def test_talisman_of_lore_adds_evasion_and_spell_accuracy(rig):
    rig(reds=(18, 4, 4))
    s = turn_of("wizard", orc("or9", 4, 17, hp=20))
    w = s["heroes"]["wizard"]
    base_eva = w["evasion"]
    _equip_slot(s, "wizard", "accessory", "Talisman of Lore")
    assert w["evasion"] == base_eva + 1
    # Stationary Wizard: base 2 + Staff 1 + Arcane Focus 1 + Talisman of Lore 1 = +5 Acc.
    out = spells.cast_hero_spell(s, QUEST, "wizard", "Firebolt", "or9", FX)
    assert out["accuracy"] == 5


def test_orcs_bane_grants_free_attack_only_against_orcs():
    s = turn_of("barbarian", orc("o1", 2, 15, hp=20), orc("g1", 1, 16, t="goblin", hp=20))
    s["heroes"]["barbarian"].update(x=1, y=15)
    _equip_slot(s, "barbarian", "mainHand", "Orc’s Bane")

    prev = dice.set_rng(FixedRng([18, 2, 2, 2, 2]))
    try:
        combat.attack(s, "barbarian", "o1", FX, weapon="Orc’s Bane", quest=QUEST)
    finally:
        dice.set_rng(prev)
    assert s["turn"]["freeAttacks"] == 1

    # Against a goblin, Orc's Bane does NOT grant a free attack (consumes the existing one, leaves 0).
    prev = dice.set_rng(FixedRng([18, 2, 2, 2, 2]))
    try:
        combat.attack(s, "barbarian", "g1", FX, weapon="Orc’s Bane", quest=QUEST)
    finally:
        dice.set_rng(prev)
    assert s["turn"]["freeAttacks"] == 0


def test_fortunes_longsword_stats_and_diagonal_reach():
    s = turn_of("barbarian", orc("o1", 2, 16, hp=20))
    b = s["heroes"]["barbarian"]
    b.update(x=1, y=15)
    _equip_slot(s, "barbarian", "mainHand", "Fortune’s Longsword")
    assert b["accuracy"] == 5 and b["power"] == 4 and b.get("diagonal") is True

    prev = dice.set_rng(FixedRng([18, 3, 3, 3, 3]))
    try:
        out = combat.attack(s, "barbarian", "o1", FX, weapon="Fortune’s Longsword", quest=QUEST)
    finally:
        dice.set_rng(prev)
    assert out["hit"] is True and out["accuracy"] == 5


def test_phantom_blade_ignores_armor_once_per_quest():
    s = turn_of("elf", orc("o1", 2, 15, hp=30, armor=3))
    e = s["heroes"]["elf"]
    e.update(x=1, y=15)
    _equip_slot(s, "elf", "mainHand", "Phantom Blade")
    assert e["accuracy"] == 6 and e["power"] == 2

    # First hit ignores Armor (2d6 = 4+4 = 8 dmg, 0 Armor subtracted).
    prev = dice.set_rng(FixedRng([18, 4, 4, 18, 4, 4]))
    try:
        first = combat.attack(s, "elf", "o1", FX, weapon="Phantom Blade", quest=QUEST)
        second = combat.attack(s, "elf", "o1", FX, weapon="Phantom Blade", quest=QUEST)
    finally:
        dice.set_rng(prev)
    assert first["damage"] == 8 and first["ignoresArmor"] is True
    assert second["damage"] == 5 and second["ignoresArmor"] is False


def test_wizards_staff_and_padded_robes():
    s = turn_of("wizard", orc("o1", 2, 16, hp=20))
    w = s["heroes"]["wizard"]
    w.update(x=1, y=15)
    s.setdefault("items", {})["wizard"] = ["Wizard’s Staff", "Padded Robes"]
    equipment.equip_from_backpack(s, "wizard", "Wizard’s Staff")
    equipment.equip_from_backpack(s, "wizard", "Padded Robes")
    assert w["accuracy"] == 4 and w["power"] == 3 and w["evasion"] == 12 and w.get("diagonal") is True

    prev = dice.set_rng(FixedRng([18, 3, 3, 3]))
    try:
        out = combat.attack(s, "wizard", "o1", FX, weapon="Wizard’s Staff", quest=QUEST)
    finally:
        dice.set_rng(prev)
    assert out["hit"] is True

    # Barbarian may not equip Wizard's Staff.
    s["items"]["barbarian"] = ["Wizard’s Staff"]
    with pytest.raises(Illegal, match="may not use"):
        equipment.equip_from_backpack(s, "barbarian", "Wizard’s Staff")


@pytest.mark.anyio
async def test_set_talisman_mode_and_set_spell_schools_via_actions(tmp_path):
    store = DocStore(tmp_path / "session.json")
    await actions.start_quest(store, 1, "server")

    # In-quest: apply_action("set_talisman_mode") toggles equipped Arcane Talisman.
    doc = store.get("game/state")
    assert doc is not None
    state = doc.data
    state["heroes"]["wizard"]["slots"]["accessory"] = "Arcane Talisman"
    await store.set("game/state", state)
    actions.apply_action(state, QUEST, "set_talisman_mode", {"hero": "wizard", "mode": "power"}, FX)
    assert state["heroes"]["wizard"]["talismanMode"] == "power"

    # Between quests (armory phase): actions.act("set_spell_schools") & actions.act("set_talisman_mode").
    state["phase"] = "armory"
    await store.set("game/state", state)
    camp_doc = store.get("campaign")
    assert camp_doc is not None
    camp_data = camp_doc.data
    camp_data["heroes"]["wizard"]["slots"]["accessory"] = "Arcane Talisman"
    await store.set("campaign", camp_data)

    after_schools = await actions.act(store, "set_spell_schools", {"hero": "wizard", "schools": ["Fire", "Earth", "Air"]})
    assert after_schools.data["heroes"]["wizard"]["spellSchools"] == ["Fire", "Earth", "Air"]

    after_mode = await actions.act(store, "set_talisman_mode", {"hero": "wizard", "mode": "accuracy"})
    assert after_mode.data["heroes"]["wizard"]["talismanMode"] == "accuracy"
