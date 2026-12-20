"""Allies (playtest, Dave, 28 Nov 2026): Sir Ragnar on the board in Quest 2.

Quest note X: the hero who opened his cell moves him, after their own turn, with 1 red die. He may not
attack, rolls 2 Defend dice and has 2 Body Points. He must reach the stairs alive for the reward.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from hqgm import actions, dice, migrations
from hqgm.rules import Illegal, allies
from hqgm.rules import zargon as rz
from hqgm.rules.intents import hero_end_turn, new_game, roll_move, step
from hqgm.rules.movement import attack_options, monster_reach
from hqgm.store import DocStore

ROOT = Path(__file__).resolve().parent.parent
Q2 = json.loads((ROOT / "data" / "quests" / "base" / "quest2.json").read_text(encoding="utf-8"))
FX = {"id": "s1", "ts": 0}


class Rig:
    """Fixed dice: red dice from ``reds`` in turn, every combat die ``face``."""
    def __init__(self, reds=(3,), face="skull"):
        self.reds, self.face = list(reds), face

    def randint(self, a, b):
        return self.reds.pop(0) if self.reds else a

    def choice(self, seq):
        return self.face if self.face in seq else seq[0]


@pytest.fixture
def rig():
    old = None

    def use(**kw):
        nonlocal old
        old = dice.set_rng(Rig(**kw))
    yield use
    if old is not None:
        dice.set_rng(old)


def found_ragnar(active: str = "dwarf") -> dict:
    """Quest 2 just after the alarm, on the ``active`` hero's turn; the heroes stand near the cell."""
    s = new_game(Q2)
    s["active"] = active
    s["turn"].update(hero=active)
    for hid, (x, y) in zip(s["order"], [(6, 11), (8, 11), (7, 10), (7, 12)], strict=True):
        s["heroes"][hid].update(x=x, y=y)
    rz.trigger_event(s, Q2, "X", 1, 0)
    s["monsters"] = {}
    return s


def test_the_alarm_puts_sir_ragnar_on_the_board_escorted_by_the_hero_whose_turn_it_is():
    s = found_ragnar("dwarf")
    r = s["allies"]["ragnar"]
    assert (r["x"], r["y"], r["hp"], r["maxHp"], r["movement"], r["evasion"], r["armor"]) == (5, 11, 6, 6, 4, 10, 1)
    assert r["escort"] == "dwarf" and r["alive"] is True


def test_trigger_event_can_name_the_escort():
    s = new_game(Q2)
    rz.trigger_event(s, Q2, "X", 1, 0, escort="elf")
    assert s["allies"]["ragnar"]["escort"] == "elf"
    with pytest.raises(Illegal, match="escort must be a hero"):
        rz.trigger_event(new_game(Q2), Q2, "X", 1, 0, escort="ragnar")


def test_the_escort_moves_him_after_their_own_turn():
    s = found_ragnar("barbarian")
    assert allies.roll(s, "ragnar") == [4]
    assert s["turn"]["allyRoll"] == 4 and s["turn"]["moveLeft"] == 0
    with pytest.raises(Illegal, match="Your own turn is over"):
        roll_move(s)                                     # the hero's own turn is over once they start moving him
    allies.step(s, Q2, "ragnar", (5, 12))
    allies.step(s, Q2, "ragnar", (6, 12), last=True)
    assert (s["allies"]["ragnar"]["x"], s["allies"]["ragnar"]["y"]) == (6, 12)
    with pytest.raises(Illegal, match="no movement left"):
        allies.step(s, Q2, "ragnar", (6, 11))
    with pytest.raises(Illegal, match="already moved"):
        allies.roll(s, "ragnar")
    hero_end_turn(s)
    assert s["active"] == "dwarf"


def test_only_the_escort_moves_him():
    s = found_ragnar("dwarf")
    s["allies"]["ragnar"]["escort"] = "elf"
    with pytest.raises(Illegal, match="moved by the Elf"):
        allies.roll(s, "ragnar")


def test_he_passes_heroes_but_does_not_end_on_one_and_walls_stop_him(rig):
    rig(reds=(6,))
    s = found_ragnar("barbarian")
    allies.roll(s, "ragnar")
    with pytest.raises(Illegal, match="cannot end his move on a hero"):
        allies.step(s, Q2, "ragnar", (6, 11), last=True)
    allies.step(s, Q2, "ragnar", (6, 11))                # over the Barbarian
    with pytest.raises(Illegal, match="diagonally"):
        allies.step(s, Q2, "ragnar", (7, 12))


def test_a_hero_cannot_end_a_move_on_sir_ragnar():
    s = found_ragnar("barbarian")
    s["turn"].update(moveRoll=3, moveLeft=3)
    with pytest.raises(Illegal, match="cannot end on Sir Ragnar"):
        step(s, Q2, (5, 11), last=True)


def test_reaching_the_stairway_marks_him_safe(rig):
    rig(reds=(1,))
    s = found_ragnar("barbarian")
    st = Q2["stairs"]
    s["allies"]["ragnar"].update(x=st["x"], y=st["y"] + 2)          # just below the stairway
    allies.roll(s, "ragnar")
    allies.step(s, Q2, "ragnar", (st["x"], st["y"] + 1), last=True)
    assert s["allies"]["ragnar"]["safe"] is True
    assert any("reaches the stairway" in e["m"] for e in s["log"])


def test_monsters_cannot_walk_through_him_and_may_attack_him():
    s = found_ragnar("barbarian")
    rz.place_monster(s, Q2, "orc", [5, 12], mid="wx1")
    assert "5,11" not in monster_reach(s, Q2, "wx1")
    opts = attack_options(s, Q2, "wx1")
    assert any(o["hero"] == "ragnar" and o.get("ally") for o in opts)
    assert "Ally Sir Ragnar (ragnar) at 5,11" in rz.situation(s, Q2)["summary"]


def test_an_orc_attacks_him_and_he_falls(rig):
    rig(reds=(18, 4, 4))                                 # hits Ragnar's Evasion 10 and deals 8 - 1 = 7 >= 6 HP
    s = found_ragnar("barbarian")
    rz.place_monster(s, Q2, "orc", [5, 12], mid="wx1")
    rz.place_monster(s, Q2, "goblin", [5, 10], mid="wx2")
    s.update(phase="zargon", active=None, turn=None)
    rz.zargon_turn(s, Q2, [{"monster": "wx1", "attack": "ragnar"}], "", FX)
    r = s["allies"]["ragnar"]
    assert r["hp"] == 0 and r["alive"] is False
    assert any("reward is lost" in e["m"] for e in s["log"])
    assert s["fx"]["ev"][0]["d"] == {"k": "a", "id": "ragnar", "name": "Sir Ragnar", "x": 5, "y": 11}
    assert s["phase"] == "heroes"                         # passive defense: turn ends immediately


def test_zargon_can_hand_him_to_a_new_escort():
    s = found_ragnar("dwarf")
    rz.gm_adjust(s, Q2, {"allies": {"ragnar": {"escort": "wizard"}}}, "The Dwarf has fallen.")
    assert s["allies"]["ragnar"]["escort"] == "wizard"
    with pytest.raises(Illegal, match="escort must be a hero"):
        rz.gm_adjust(s, Q2, {"allies": {"ragnar": {"escort": "zargon"}}}, "No.")
    with pytest.raises(Illegal, match="cannot be adjusted"):
        rz.gm_adjust(s, Q2, {"allies": {"ragnar": {"attack": 3}}}, "No.")


def test_a_save_from_before_allies_gets_sir_ragnar_on_load():
    s = found_ragnar("dwarf")
    del s["allies"]
    s["schemaVersion"] = 1          # saved before step 2
    store = DocStore()

    async def go():
        await store.set("game/state", s)
        await store.set("zargon/quest2", Q2)
        assert await migrations.migrate_store(store)
        return store.get("game/state").data
    data = asyncio.run(go())
    ragnar = data["allies"]["ragnar"]
    assert ragnar["escort"] == "dwarf" and (ragnar["x"], ragnar["y"]) == (5, 11)


def test_the_board_actions_move_him():
    dice_old = dice.set_rng(Rig(reds=(4,)))
    try:
        s = found_ragnar("barbarian")
        actions.apply_action(s, Q2, "ally_roll", {"ally": "ragnar", "hero": "barbarian"}, FX)
        actions.apply_action(s, Q2, "ally_step", {"ally": "ragnar", "to": [5, 12], "last": True}, FX)
        assert (s["allies"]["ragnar"]["y"], s["turn"]["allyLeft"]) == (12, 0)
    finally:
        dice.set_rng(dice_old)


# ----- Dave's ruling (28 Nov 2026): hidden traps spring under Sir Ragnar as under a hero -----

def q2_with(kind: str, x: int = 5, y: int = 12) -> dict:
    q = json.loads(json.dumps(Q2))
    q["traps"] = q.get("traps", []) + [{"x": x, "y": y, "kind": kind}]
    return q


def test_a_hidden_pit_under_him_costs_hp_and_ends_his_move():
    q = q2_with("pit")
    s = found_ragnar("barbarian")
    allies.roll(s, "ragnar")
    out = allies.step(s, q, "ragnar", (5, 12), fx=FX)
    assert out["trap"] == "pit" and s["allies"]["ragnar"]["hp"] == 5
    assert s["turn"]["allyLeft"] == 0 and s["traps"]["5,12"]["sprung"] is True
    assert s["active"] == "barbarian"                     # the escort still ends the turn themselves
    hero_end_turn(s)


def test_a_spear_misses_on_low_d6_and_is_spent(rig):
    rig(reds=(2,))
    q = q2_with("spear")
    s = found_ragnar("barbarian")
    allies.roll(s, "ragnar")
    out = allies.step(s, q, "ragnar", (5, 12), fx=FX)
    assert out["damage"] == 0 and s["allies"]["ragnar"]["hp"] == 6
    assert "5,12" in s["trapsGone"] and s["turn"]["allyLeft"] == 0


def test_a_falling_block_makes_him_step_off_before_the_turn_ends(rig):
    rig(reds=(1, 1))                                      # 2 damage, survives (4 HP left)
    q = q2_with("block")
    s = found_ragnar("barbarian")
    allies.roll(s, "ragnar")
    out = allies.step(s, q, "ragnar", (5, 12), fx=FX)
    assert out["mustLeave"] and s["turn"]["allyLeft"] == 1
    with pytest.raises(Illegal, match="move him off the rubble"):
        hero_end_turn(s)
    allies.step(s, q, "ragnar", (6, 12))
    assert "allyLeaveBlock" not in s["turn"] and s["turn"]["allyLeft"] == 0
    hero_end_turn(s)


def test_a_trap_can_kill_him(rig):
    rig(reds=(5, 5))                                      # falling block rolls 5+ -> 4 dmg, lethal at 3 HP
    q = q2_with("block")
    s = found_ragnar("barbarian")
    s["allies"]["ragnar"]["hp"] = 3
    allies.roll(s, "ragnar")
    allies.step(s, q, "ragnar", (5, 12), fx=FX)
    assert s["allies"]["ragnar"]["alive"] is False and "allyLeaveBlock" not in s["turn"]
    hero_end_turn(s)
