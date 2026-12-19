"""Mid-quest 4-slot equipment swaps (GDD v1.4 section 10): Equip / Unequip from Backpack costs 1 Action,
enforces class restrictions and 2-Handed <-> Off-Hand auto-swaps, and preserves kit at quest end."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, turn_of

from hqgm.actions import apply_action
from hqgm.rules import Illegal, equipment
from hqgm.rules import campaign as camp


def test_dwarf_equips_borins_armor_mid_quest_and_keeps_it():
    s = turn_of("dwarf")
    s["items"] = {"dwarf": ["Borin\u2019s Armor"]}
    before_arm = s["heroes"]["dwarf"]["armor"]
    apply_action(s, QUEST, "equip_gear", {"hero": "dwarf", "item": "Borin\u2019s Armor"}, FX)
    d = s["heroes"]["dwarf"]
    assert d["slots"]["body"] == "Borin\u2019s Armor"
    assert d["armor"] == before_arm + 3
    assert s["turn"]["actionsLeft"] == 1
    assert s["items"]["dwarf"] == []
    c = camp.new_campaign()
    camp.end_quest(c, s, QUEST, "won")
    assert c["heroes"]["dwarf"]["slots"]["body"] == "Borin\u2019s Armor"


def test_what_cannot_be_equipped():
    s = turn_of("wizard")
    s["items"] = {"wizard": ["Plate Mail", "Potion of Healing"]}
    with pytest.raises(Illegal, match="may not use"):
        equipment.equip_from_backpack(s, "wizard", "Plate Mail")
    with pytest.raises(Illegal, match="cannot be equipped"):
        equipment.equip_from_backpack(s, "wizard", "Potion of Healing")


def test_two_handed_weapon_swaps_out_offhand_shield():
    s = turn_of("barbarian")
    s["items"] = {"barbarian": ["Buckler", "Greataxe"]}
    apply_action(s, QUEST, "equip_gear", {"hero": "barbarian", "item": "Buckler"}, FX)
    assert s["heroes"]["barbarian"]["slots"]["offHand"] == "Buckler"
    apply_action(s, QUEST, "equip_gear", {"hero": "barbarian", "item": "Greataxe"}, FX)
    b = s["heroes"]["barbarian"]
    assert b["slots"]["mainHand"] == "Greataxe" and b["slots"]["offHand"] is None
    assert "Buckler" in s["items"]["barbarian"] and "Shortsword" in s["items"]["barbarian"]


def test_plate_mail_reduces_movement_only_while_equipped():
    s = turn_of("barbarian")
    s["items"] = {"barbarian": ["Plate Mail"]}
    assert s["heroes"]["barbarian"]["movement"] == 6
    apply_action(s, QUEST, "equip_gear", {"hero": "barbarian", "item": "Plate Mail"}, FX)
    assert s["heroes"]["barbarian"]["movement"] == 5 and s["heroes"]["barbarian"]["armor"] == 3
    apply_action(s, QUEST, "unequip_gear", {"hero": "barbarian", "slot": "body"}, FX)
    assert s["heroes"]["barbarian"]["movement"] == 6 and s["heroes"]["barbarian"]["armor"] == 0


def test_a_robbed_hero_cannot_equip_gear():
    q = dict(QUEST, equipmentTaken={"attack": 1, "defend": 2})
    s = turn_of("barbarian")
    equipment.take(s, q)
    s["items"]["barbarian"] = ["Leather Armor"]
    with pytest.raises(Illegal, match="cannot use any equipment"):
        equipment.equip_from_backpack(s, "barbarian", "Leather Armor")
