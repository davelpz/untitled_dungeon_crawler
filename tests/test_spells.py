"""Hero elemental spells (GDD v1.4 section 12): cooldown-based casting, 12 starter spells across Fire/Water/Earth/Air,
Arcane Focus, Arcane Talisman toggle, and FX events."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, orc, turn_of

from hqgm.rules import Illegal, effects, equipment
from hqgm.rules.spells import cast_hero_spell


def test_spell_school_turn_and_cooldown():
    s = turn_of("wizard", orc("or9", 4, 17))
    with pytest.raises(Illegal, match="does not know"):
        cast_hero_spell(s, QUEST, "wizard", "Stone Fist", "or9", FX)
    with pytest.raises(Illegal, match="Wizard's turn"):
        cast_hero_spell(turn_of("barbarian"), QUEST, "wizard", "Courage", "barbarian", FX)
    cast_hero_spell(s, QUEST, "wizard", "Tempest", "or9", FX)
    assert s["heroes"]["wizard"]["cooldowns"]["Tempest"] == 4
    assert s["monsters"]["or9"]["actionsPenalty"] == 1
    with pytest.raises(Illegal, match="cooldown"):
        cast_hero_spell(s, QUEST, "wizard", "Tempest", "or9", FX)


def test_line_of_sight_is_needed():
    s = turn_of("wizard", orc("or9", 3, 18))
    with pytest.raises(Illegal, match="cannot see"):
        cast_hero_spell(s, QUEST, "wizard", "Firebolt", "or9", FX)


def test_firebolt_and_fireball_hit_and_ignore_armor(rig):
    rig(reds=(18, 4, 5))
    s = turn_of("wizard", orc("or9", 4, 17, hp=10, armor=3))
    out = cast_hero_spell(s, QUEST, "wizard", "Firebolt", "or9", FX)
    assert out["hit"] is True and out["damage"] == 9
    assert s["monsters"]["or9"]["hp"] == 1
    assert s["heroes"]["wizard"]["cooldowns"]["Firebolt"] == 1

    # Fireball AoE hits primary + orthogonally adjacent monsters (ignores Armor):
    rig(reds=(18, 3, 3, 3, 18, 2, 2, 2))
    s2 = turn_of("wizard", orc("or1", 4, 17, hp=12, armor=4), orc("or2", 4, 16, hp=12, armor=4))
    cast_hero_spell(s2, QUEST, "wizard", "Fireball", "or1", FX)
    assert s2["monsters"]["or1"]["hp"] == 3 and s2["monsters"]["or2"]["hp"] == 6


def test_the_cast_comes_before_its_result_in_the_log(rig):
    rig(reds=(18, 5, 5))
    s = turn_of("wizard", orc("or9", 4, 17))
    before = len(s["log"])
    cast_hero_spell(s, QUEST, "wizard", "Firebolt", "or9", FX)
    lines = [e["m"] for e in s["log"][before:]]
    assert "casts Firebolt" in lines[0]


def test_frost_dart_chills_and_wind_blast_pushes(rig):
    rig(reds=(18, 4))
    s = turn_of("wizard", orc("or9", 4, 16, hp=10))
    cast_hero_spell(s, QUEST, "wizard", "Frost Dart", "or9", FX)
    assert s["monsters"]["or9"]["movePenalty"] == 2

    rig(reds=(18, 3))
    s2 = turn_of("wizard", orc("or9", 2, 15, hp=10))
    s2["heroes"]["wizard"].update(x=2, y=14)
    s2["heroes"]["dwarf"].update(x=1, y=16)
    cast_hero_spell(s2, QUEST, "wizard", "Wind Blast", "or9", FX)
    assert s2["monsters"]["or9"]["y"] == 17


def test_stone_fist_mitigated_by_armor_and_rock_skin_adds_armor(rig):
    rig(reds=(15, 3, 4))
    s = turn_of("elf", orc("or9", 1, 17, hp=10, armor=3))
    s["heroes"]["elf"].update(x=1, y=15)
    out = cast_hero_spell(s, QUEST, "elf", "Stone Fist", "or9", FX)
    # 7 raw - 3 armor = 4 dmg
    assert out["damage"] == 4 and s["monsters"]["or9"]["hp"] == 6

    cast_hero_spell(s, QUEST, "elf", "Rock Skin", "barbarian", FX)
    assert effects.has(s["heroes"]["barbarian"], "rockSkin")
    assert equipment.effective_stats("barbarian", s["heroes"]["barbarian"])["armor"] == 2
    effects.damage_hero(s, "barbarian", 1, "Test")
    assert not effects.has(s["heroes"]["barbarian"], "rockSkin")


def test_courage_swift_wind_veil_of_mist_and_water_of_healing():
    s = turn_of("wizard", orc("or9", 4, 17))
    cast_hero_spell(s, QUEST, "wizard", "Courage", "barbarian", FX)
    assert effects.has(s["heroes"]["barbarian"], "courage")
    cast_hero_spell(s, QUEST, "wizard", "Swift Wind", "barbarian", FX)
    assert effects.has(s["heroes"]["barbarian"], "moveMult")

    s2 = turn_of("wizard")
    s2["heroes"]["barbarian"]["hp"] = 8
    cast_hero_spell(s2, QUEST, "wizard", "Water of Healing", "barbarian", FX)
    assert s2["heroes"]["barbarian"]["hp"] == 12
    cast_hero_spell(s2, QUEST, "wizard", "Veil of Mist", "barbarian", FX)
    assert effects.has(s2["heroes"]["barbarian"], "veilOfMist")


def test_spell_fx_events_are_emitted(rig):
    rig(reds=(18, 4, 4))
    s = turn_of("wizard", orc("or9", 4, 17, hp=20))
    cast_hero_spell(s, QUEST, "wizard", "Firebolt", "or9", FX)
    assert s["fx"]["ev"][0]["type"] == "spell"
    cast_hero_spell(s, QUEST, "wizard", "Tempest", "or9", FX)
    assert s["fx"]["ev"][0]["fx"] == "tempest"


def test_pass_through_rock_and_veil_of_mist_expire_without_last_step():
    """Issue #6: MOVE_ONLY effects expire when committing a move via non-Move action or ending turn after stepping,
    but stay on an ally until that ally actually moves."""
    from hqgm.actions import apply_action

    s = turn_of("elf")
    # Cast Pass Through Rock on self, start move, take 1 step without last=True, then end turn -> must clear!
    cast_hero_spell(s, QUEST, "elf", "Pass Through Rock", "elf", FX)
    assert effects.has(s["heroes"]["elf"], "passThroughRock")
    apply_action(s, QUEST, "start_move", {}, FX)
    ex, ey = s["heroes"]["elf"]["x"], s["heroes"]["elf"]["y"]
    apply_action(s, QUEST, "step", {"to": [ex + 1, ey]}, FX)  # no last=True
    assert effects.has(s["heroes"]["elf"], "passThroughRock")
    apply_action(s, QUEST, "end_turn", {}, FX)
    assert not effects.has(s["heroes"]["elf"], "passThroughRock")

    # Cast Veil of Mist on Barbarian during Wizard's turn -> must persist until Barbarian's turn!
    s2 = turn_of("wizard")
    cast_hero_spell(s2, QUEST, "wizard", "Veil of Mist", "barbarian", FX)
    assert effects.has(s2["heroes"]["barbarian"], "veilOfMist")
    apply_action(s2, QUEST, "end_turn", {}, FX)
    assert effects.has(s2["heroes"]["barbarian"], "veilOfMist")


def test_pass_through_rock_walks_through_walls_and_blocks_ending_in_rock():
    """Pass Through Rock lets a hero walk straight through walls, while still forbidding ending in solid rock."""
    from hqgm.actions import apply_action

    s = turn_of("elf")
    s["heroes"]["elf"].update(x=1, y=17)  # solid south wall at H:1:18 (no door)
    cast_hero_spell(s, QUEST, "elf", "Pass Through Rock", "elf", FX)
    assert effects.has(s["heroes"]["elf"], "passThroughRock")
    apply_action(s, QUEST, "start_move", {}, FX)
    apply_action(s, QUEST, "step", {"to": [1, 18], "last": True}, FX)
    assert (s["heroes"]["elf"]["x"], s["heroes"]["elf"]["y"]) == (1, 18)
    assert not effects.has(s["heroes"]["elf"], "passThroughRock")

    # Ending movement inside solid rock (last=True) is refused.
    q_rock = {**QUEST, "rock": ["2,18"]}
    s2 = turn_of("elf")
    s2["heroes"]["elf"].update(x=1, y=18)
    cast_hero_spell(s2, QUEST, "elf", "Pass Through Rock", "elf", FX)
    apply_action(s2, q_rock, "start_move", {}, FX)
    with pytest.raises(Illegal, match="solid rock"):
        apply_action(s2, q_rock, "step", {"to": [2, 18], "last": True}, FX)


def test_arcane_focus_bonus_suppressed_after_moving(rig):
    """Wizard's Arcane Focus adds +1 offensive spell Accuracy only if they have not moved this turn."""
    # Stationary Wizard: base Acc 2 + Staff 1 + Arcane Focus 1 = +4 Acc.
    rig(reds=(10, 4, 4))
    s_still = turn_of("wizard", orc("or9", 4, 17, hp=20, evasion=14))
    out_still = cast_hero_spell(s_still, QUEST, "wizard", "Firebolt", "or9", FX)
    assert out_still["accuracy"] == 4 and out_still["hit"] is True

    # Wizard who moved this turn: base Acc 2 + Staff 1 = +3 Acc (Arcane Focus suppressed -> 10+3=13 misses Eva 14).
    rig(reds=(10, 4, 4))
    s_moved = turn_of("wizard", orc("or9", 4, 17, hp=20, evasion=14))
    s_moved["turn"]["movedThisTurn"] = True
    out_moved = cast_hero_spell(s_moved, QUEST, "wizard", "Firebolt", "or9", FX)
    assert out_moved["accuracy"] == 3 and out_moved["hit"] is False
