"""Traps (GDD v1.4 section 11.4): hidden traps end the current Move action (not the whole turn),
revealed traps may be jumped (2 squares, 2-6 on 1d6 clears; 1 fails) or disarmed (1 Action: Dwarf 2-6,
Toolkit 4-6)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from rigs import FX

from hqgm.actions import apply_action
from hqgm.rules import Illegal, traps
from hqgm.rules.intents import new_game

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
Q2 = json.loads((ROOT / "data" / "quests" / "base" / "quest2.json").read_text(encoding="utf-8"))


def q_with(kind: str, x: int = 3, y: int = 16) -> dict:
    q = copy.deepcopy(Q1)
    q["traps"] = [{"x": x, "y": y, "kind": kind}]
    return q


def at(q: dict, hero: str = "barbarian", x: int = 3, y: int = 15, moves: int = 4) -> dict:
    s = new_game(q)
    s["active"] = hero
    s["turn"].update(hero=hero, moveLeft=moves, actionsLeft=1, sx=x, sy=y)
    s["heroes"][hero].update(x=x, y=y)
    return s


def test_hidden_pit_costs_1_hp_ends_current_move_and_stays_open():
    q = q_with("pit")
    s = at(q)
    hp = s["heroes"]["barbarian"]["hp"]
    apply_action(s, q, "step", {"to": [3, 16]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp - 1
    assert s["turn"]["moveLeft"] == 0 and s["active"] == "barbarian"   # Move ends, turn stays active
    assert s["traps"]["3,16"]["sprung"] is True


def test_spear_dodged_lets_hero_carry_on_and_hit_ends_move(rig):
    q = q_with("spear")
    s = at(q)
    hp = s["heroes"]["barbarian"]["hp"]
    rig(reds=(2,))                                                     # 1-3 dodges spear
    apply_action(s, q, "step", {"to": [3, 16]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp and s["turn"]["moveLeft"] == 3 and "3,16" in s["trapsGone"]

    s2 = at(q)
    rig(reds=(5,))                                                     # 4-6 hits
    apply_action(s2, q, "step", {"to": [3, 16]}, FX)
    assert s2["heroes"]["barbarian"]["hp"] == hp - 1 and s2["turn"]["moveLeft"] == 0


def test_falling_block_hurts_and_requires_stepping_off(rig):
    q = q_with("block")
    s = at(q)
    hp = s["heroes"]["barbarian"]["hp"]
    rig(reds=(4,))                                                     # (4+1)//2 = 2 dmg
    apply_action(s, q, "step", {"to": [3, 16]}, FX)
    assert s["heroes"]["barbarian"]["hp"] == hp - 2
    assert s["turn"]["leaveBlock"] == "3,16" and s["turn"]["moveLeft"] == 1
    with pytest.raises(Illegal, match="rubble"):
        apply_action(s, q, "end_turn", {}, FX)
    apply_action(s, q, "step", {"to": [3, 15]}, FX)
    assert "leaveBlock" not in s["turn"] and s["traps"]["3,16"]["sprung"] is True


def test_hero_falling_to_trap_passes_turn():
    q = q_with("pit")
    s = at(q)
    s["heroes"]["barbarian"]["hp"] = 1
    apply_action(s, q, "step", {"to": [3, 16]}, FX)
    assert not s["heroes"]["barbarian"]["alive"] and s["active"] == "dwarf"


def test_jumping_a_revealed_pit_d6_rules(rig):
    q = q_with("pit")
    s = at(q)
    traps.found_by_search(s, q, {"3,16"})
    hp = s["heroes"]["barbarian"]["hp"]
    rig(reds=(4,))                                                     # 2-6 clears
    apply_action(s, q, "jump", {"trap": [3, 16], "to": [3, 17]}, FX)
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (3, 17)
    assert s["heroes"]["barbarian"]["hp"] == hp and s["turn"]["moveLeft"] == 2

    # Roll 1 fails jump and triggers pit:
    s2 = at(q)
    traps.found_by_search(s2, q, {"3,16"})
    rig(reds=(1,))
    apply_action(s2, q, "jump", {"trap": [3, 16], "to": [3, 17]}, FX)
    assert (s2["heroes"]["barbarian"]["x"], s2["heroes"]["barbarian"]["y"]) == (3, 16)
    assert s2["heroes"]["barbarian"]["hp"] == hp - 1 and s2["turn"]["moveLeft"] == 0


def test_dwarf_and_toolkit_disarm_d6_rules(rig):
    q = q_with("pit")
    s = at(q, hero="dwarf")
    traps.found_by_search(s, q, {"3,16"})
    rig(reds=(2,))                                                     # Dwarf succeeds on 2-6
    apply_action(s, q, "disarm", {"trap": [3, 16]}, FX)
    assert "3,16" in s["trapsGone"] and s["turn"]["actionsLeft"] == 0

    # Non-Dwarf needs Toolkit (4-6 succeeds; 1-3 fails and triggers):
    s2 = at(q, hero="elf")
    traps.found_by_search(s2, q, {"3,16"})
    with pytest.raises(Illegal, match="Toolkit"):
        apply_action(s2, q, "disarm", {"trap": [3, 16]}, FX)
    s2["items"] = {"elf": ["Toolkit"]}
    hp = s2["heroes"]["elf"]["hp"]
    rig(reds=(3,))                                                     # 3 fails for Toolkit
    apply_action(s2, q, "disarm", {"trap": [3, 16]}, FX)
    assert s2["heroes"]["elf"]["hp"] == hp - 1 and s2["traps"]["3,16"]["sprung"] is True

    s3 = at(q, hero="elf")
    traps.found_by_search(s3, q, {"3,16"})
    s3["items"] = {"elf": ["Toolkit"]}
    rig(reds=(4,))                                                     # 4 succeeds for Toolkit
    apply_action(s3, q, "disarm", {"trap": [3, 16]}, FX)
    assert "3,16" in s3["trapsGone"]


def test_quest_2_chest_trap_disarm(rig):
    s = new_game(Q2)
    s["active"] = "dwarf"
    s["turn"].update(hero="dwarf", actionsLeft=2)
    chest = next(f for f in Q2["furniture"] if f.get("note") == "A")
    cx, cy = chest["x"], chest["y"]
    s["heroes"]["dwarf"].update(x=cx + 1, y=cy)
    traps.found_by_search(s, Q2, {f"{cx},{cy}"})
    rig(reds=(5,))
    apply_action(s, Q2, "disarm", {"trap": [cx, cy]}, FX)
    assert "A" in s["trapsDisarmed"]


def test_loose_ceiling_recognizes_borins_armor_with_curly_apostrophe(rig):
    """Issue #7: Quest 13 loose_ceiling matches Borin's Armor regardless of curly vs straight apostrophe."""
    s = new_game(Q2)
    s["heroes"]["dwarf"]["slots"]["body"] = "Borin\u2019s Armor"
    rig(reds=(5,))  # 5 would hurt without armor/helm (4-6), but Borin's Armor protects up to 5 (only 6 hurts)
    out = traps.loose_ceiling(s, "dwarf", FX)
    assert out["helmet"] is True and out["damage"] == 0
