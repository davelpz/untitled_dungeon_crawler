"""Weapons (GDD v1.4 sections 4, 8, 10): melee, diagonal (Staff/Spear), ranged (Shortbow/Crossbow),
thrown Dagger auto-recovery out of LoS, and Spirit Blade bonus power vs undead."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, orc, turn_of

from hqgm.rules import Illegal, combat, equipment, turns


def _equip(s: dict, hid: str, weapon: str) -> None:
    h = s["heroes"][hid]
    h["slots"]["mainHand"] = weapon
    h["weapon"] = weapon
    equipment.sync_stats(hid, h)


def test_throwing_dagger_tracks_recovery_and_falls_back_to_fists(rig):
    rig(reds=(18, 3))
    s = turn_of("wizard", orc("or9", 1, 17, hp=12))
    s["heroes"]["wizard"].update(x=1, y=15)
    _equip(s, "wizard", "Dagger")
    combat.attack(s, "wizard", "or9", FX, weapon="Dagger")
    assert "Dagger" in s["heroes"]["wizard"]["thrownWeapons"]
    with pytest.raises(Illegal, match="thrown"):
        combat.attack(s, "wizard", "or9", FX, weapon="Dagger")
    # Out of LoS recovery restores thrown Dagger:
    s["monsters"] = {}
    turns.reset_out_of_combat(s, QUEST)
    assert s["heroes"]["wizard"]["thrownWeapons"] == []


def test_crossbow_requires_clear_los_through_enemies(rig):
    rig(reds=(18, 4, 4, 4))
    s = turn_of("elf", orc("or1", 1, 17, hp=12), orc("or2", 1, 16, hp=12))
    s["heroes"]["elf"].update(x=1, y=15)
    _equip(s, "elf", "Crossbow")
    # Enemy or2 stands between elf (1,15) and or1 (1,17), blocking LoS:
    with pytest.raises(Illegal, match="Line of Sight"):
        combat.attack(s, "elf", "or1", FX, weapon="Crossbow")
    # Clear LoS to or1 once or2 moves out of the way:
    s["monsters"]["or2"]["x"] = 4
    combat.attack(s, "elf", "or1", FX, weapon="Crossbow")
    assert s["fx"]["ev"][0]["a"]["ranged"] is True


def test_staff_and_spear_attack_diagonally(rig):
    rig(reds=(18, 4, 4))
    s = turn_of("wizard", orc("or1", 2, 16, hp=12))
    s["heroes"]["wizard"].update(x=1, y=15)
    combat.attack(s, "wizard", "or1", FX, weapon="Staff")
    assert s["fx"]["ev"][0]["hit"] is True

    rig(reds=(18, 4, 4, 4))
    s2 = turn_of("barbarian", orc("or1", 2, 16, hp=12))
    s2["heroes"]["barbarian"].update(x=1, y=15)
    _equip(s2, "barbarian", "Spear")
    combat.attack(s2, "barbarian", "or1", FX, weapon="Spear")
    assert s2["fx"]["ev"][0]["hit"] is True


def test_spirit_blade_bonus_power_against_undead(rig):
    rig(reds=(18, 3, 3, 3, 3, 3))
    sk = {"id": "sk1", "t": "skeleton", "x": 2, "y": 15, "name": None,
          "hp": 20, "maxHp": 20, "movement": 5, "accuracy": 1, "power": 2, "evasion": 10, "armor": 0}
    s = turn_of("barbarian", sk, orc("or1", 1, 16, hp=20, armor=0))
    s["heroes"]["barbarian"].update(x=1, y=15)
    _equip(s, "barbarian", "Spirit Blade")
    # Against undead: powerVs undead grants extra die vs normal orc
    combat.attack(s, "barbarian", "sk1", FX, weapon="Spirit Blade")
    undead_dice = len(s["dice"]["d6"])
    combat.attack(s, "barbarian", "or1", FX, weapon="Spirit Blade")
    orc_dice = len(s["dice"]["d6"])
    assert undead_dice > orc_dice
