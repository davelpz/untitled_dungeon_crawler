"""Targeted unit tests for backend rules edge cases (issue #13)."""

from __future__ import annotations

import json

import pytest

from hqgm import dice, sets
from hqgm.rules import (
    Illegal,
    abilities,
    combat,
    effects,
    equipment,
    events,
    intents,
    items,
    options,
    spells,
    tactics,
    turns,
    zargon,
)


class _FixedRng:
    def __init__(self, d20: int = 18, d6: int = 4):
        self.d20 = d20
        self.d6 = d6

    def choice(self, seq):
        return seq[0]

    def randint(self, a: int, b: int) -> int:
        if b == 20:
            return max(a, min(b, self.d20))
        return max(a, min(b, self.d6))


def _fresh_state():
    q1 = json.loads(sets.quest_file(sets.BASE, 1).read_text(encoding="utf-8"))
    return intents.new_game(q1), q1


def _place_orc(state, mid="o1", x=2, y=15, **extra):
    m = {"id": mid, "t": "orc", "x": x, "y": y, "hp": 6, "maxHp": 6, "body": 6, "maxBody": 6,
         "movement": 6, "accuracy": 2, "power": 2, "evasion": 10, "armor": 1, **extra}
    state.setdefault("monsters", {})[mid] = m
    state.setdefault("seenM", []).append(mid)
    return m


# 1. Rock Skin crumbling syncs hero["armor"] immediately.

def test_rock_skin_crumble_syncs_hero_armor():
    state, q1 = _fresh_state()
    state["active"] = "elf"
    turns.fresh_turn(state, "elf")
    base_arm = state["heroes"]["barbarian"]["armor"]
    spells.cast_hero_spell(state, q1, "elf", "Rock Skin", "barbarian", {"id": "s1", "ts": 1})
    assert state["heroes"]["barbarian"]["armor"] == base_arm + 2

    effects.damage_hero(state, "barbarian", 1, "Trap")
    assert not effects.has(state["heroes"]["barbarian"], "rockSkin")
    assert state["heroes"]["barbarian"]["armor"] == base_arm


# 2. Active Hero Abilities spend an Action instead of consuming freeAttacks.

def test_active_ability_spends_action_and_preserves_free_attacks():
    state, q1 = _fresh_state()
    barb = state["heroes"]["barbarian"]
    _place_orc(state, "o1", x=barb["x"] + 1, y=barb["y"])
    state["turn"]["actionsLeft"] = 2
    state["turn"]["freeAttacks"] = 1

    prev = dice.set_rng(_FixedRng(d20=18, d6=2))
    try:
        abilities.use_ability(state, q1, "barbarian", "Reckless Strike", "o1", {"id": "s1", "ts": 1})
    finally:
        dice.set_rng(prev)

    assert state["turn"]["actionsLeft"] == 1
    assert state["turn"]["freeAttacks"] == 1


# 3. open_door locks undo_move; Nimble Step + start_move preserves moveActionSpent.

def test_open_door_locks_undo_move_without_clearing_remaining_steps():
    state, q1 = _fresh_state()
    barb = state["heroes"]["barbarian"]
    barb["x"], barb["y"] = 3, 16
    intents.start_move(state, "barbarian")
    intents.step(state, q1, [3, 17], "barbarian")
    assert state["turn"]["moveLeft"] == 5

    intents.open_door(state, q1, "H:3:18", "barbarian")
    assert state["turn"]["noUndo"] is True
    assert state["turn"]["moveLeft"] == 5
    with pytest.raises(Illegal, match="cannot be taken back"):
        intents.undo_move(state, "barbarian")


def test_nimble_step_after_start_move_preserves_move_action_spent_on_undo():
    state, q1 = _fresh_state()
    state["active"] = "elf"
    turns.fresh_turn(state, "elf")
    elf = state["heroes"]["elf"]
    elf["x"], elf["y"] = 2, 16
    state["turn"]["freeSteps"] = 2
    intents.start_move(state, "elf")
    assert state["turn"]["actionsLeft"] == 1
    assert state["turn"]["moveActionSpent"] is True

    intents.step(state, q1, [3, 16], "elf")
    assert state["turn"]["moveActionSpent"] is True
    assert state["turn"]["freeSteps"] == 1

    intents.undo_move(state, "elf")
    assert (elf["x"], elf["y"]) == (2, 16)
    assert state["turn"]["actionsLeft"] == 2
    assert state["turn"]["freeSteps"] == 2
    assert state["turn"]["moveActionSpent"] is False


# 4. thrownWeapons stat exclusion, sync on throw/recover, and equip/unequip/give blocking.

def test_thrown_weapon_excluded_from_stats_and_blocked_from_swap_unequip_give():
    state, q1 = _fresh_state()
    barb = state["heroes"]["barbarian"]
    barb["slots"] = {"mainHand": "Dagger", "offHand": None, "body": None, "accessory": None}
    equipment.sync_stats("barbarian", barb)
    base_acc = barb["accuracy"] - 2  # Dagger gives +2 Accuracy
    assert barb["accuracy"] == base_acc + 2

    state.setdefault("items", {})["barbarian"] = ["Shortsword"]
    _place_orc(state, "o1", x=4, y=14)
    state["heroes"]["dwarf"]["x"], state["heroes"]["dwarf"]["y"] = 1, 17
    state["heroes"]["elf"]["x"], state["heroes"]["elf"]["y"] = 2, 17
    state["heroes"]["wizard"]["x"], state["heroes"]["wizard"]["y"] = 3, 17

    prev = dice.set_rng(_FixedRng(d20=18, d6=1))
    try:
        combat.attack(state, "barbarian", "o1", {"id": "s1", "ts": 1}, weapon="Dagger", quest=q1)
    finally:
        dice.set_rng(prev)

    assert "Dagger" in barb["thrownWeapons"]
    assert barb["accuracy"] == base_acc
    assert equipment.effective_stats("barbarian", barb)["accuracy"] == base_acc

    # Cannot equip/swap, unequip, or give away a thrown weapon.
    with pytest.raises(Illegal, match="thrown"):
        equipment.equip_from_backpack(state, "barbarian", "Shortsword")
    with pytest.raises(Illegal, match="thrown"):
        equipment.unequip_slot(state, "barbarian", "mainHand")
    with pytest.raises(Illegal, match="thrown"):
        items.give_item(state, "barbarian", "dwarf", "Dagger")

    # Fighting with fists while Dagger is thrown must NOT double-subtract Dagger's +2 Accuracy.
    _place_orc(state, "o2", x=barb["x"] + 1, y=barb["y"])
    opts = options.attacks(state, "barbarian", barb, state["monsters"]["o2"])
    fists_opt = next(o for o in opts if o["how"] == "fists")
    assert fists_opt["accuracy"] == base_acc

    # Recovering out of combat restores Dagger stats immediately.
    state["monsters"].clear()
    turns.reset_out_of_combat(state, q1)
    assert barb["thrownWeapons"] == []
    assert barb["accuracy"] == base_acc + 2


# 5. gm_adjust schema & clamping.

def test_gm_adjust_slots_spell_schools_talisman_and_hp_body_clamping():
    state, q1 = _fresh_state()
    # Patch slots and spellSchools cleanly.
    zargon.gm_adjust(state, q1, {
        "heroes": {
            "barbarian": {"slots": {"body": "Chainmail"}},
            "wizard": {"spellSchools": ["Fire", "Earth", "Air"], "talismanMode": "power"},
        }
    }, "Grant gear and schools.")
    assert state["heroes"]["barbarian"]["slots"]["body"] == "Chainmail"
    assert state["heroes"]["barbarian"]["slots"]["mainHand"] == "Shortsword"
    assert state["heroes"]["barbarian"]["armor"] == 2
    assert state["heroes"]["wizard"]["spellSchools"] == ["Fire", "Earth", "Air"]
    assert state["heroes"]["wizard"]["talismanMode"] == "power"

    # Reject invalid talismanMode, invalid slot, invalid spell school.
    with pytest.raises(Illegal, match="talismanMode"):
        zargon.gm_adjust(state, q1, {"heroes": {"wizard": {"talismanMode": "bad"}}}, "Bad mode")
    with pytest.raises(Illegal, match="Unknown equipment slot"):
        zargon.gm_adjust(state, q1, {"heroes": {"wizard": {"slots": {"hat": "Helmet"}}}}, "Bad slot")
    with pytest.raises(Illegal, match="spellSchools"):
        zargon.gm_adjust(state, q1, {"heroes": {"wizard": {"spellSchools": ["Chaos"]}}}, "Bad school")

    # Clamping body on a v1.4 hero clamps against maxHp and mirrors hp <-> body.
    state["heroes"]["barbarian"]["body"] = state["heroes"]["barbarian"]["hp"]
    zargon.gm_adjust(state, q1, {"heroes": {"barbarian": {"body": 999}}}, "Overheal")
    assert state["heroes"]["barbarian"]["hp"] == state["heroes"]["barbarian"]["maxHp"]
    assert state["heroes"]["barbarian"]["body"] == state["heroes"]["barbarian"]["maxHp"]

    zargon.gm_adjust(state, q1, {"heroes": {"barbarian": {"hp": 5}}}, "Damage")
    assert state["heroes"]["barbarian"]["hp"] == 5
    assert state["heroes"]["barbarian"]["body"] == 5


# 6. Dread spell & monster edge cases.

def test_cast_dread_spell_blocks_asleep_statue_and_double_staggered_monster():
    state, q1 = _fresh_state()
    state["phase"] = "zargon"
    state["active"] = None
    _place_orc(state, "statue1", x=4, y=15, statue="asleep")
    _place_orc(state, "stag1", x=4, y=16, actionsPenalty=2)

    with pytest.raises(Illegal, match="cannot act"):
        spells.cast_dread_spell(state, q1, "statue1", "Fear", "barbarian", {"id": "z1", "ts": 1})
    with pytest.raises(Illegal, match="cannot act"):
        spells.cast_dread_spell(state, q1, "stag1", "Fear", "barbarian", {"id": "z2", "ts": 2})


def test_dread_ball_of_flame_respects_cannot_defend_and_mine_gold():
    state, q1 = _fresh_state()
    state["phase"] = "zargon"
    state["active"] = None
    _place_orc(state, "c1", x=4, y=15, accuracy=0)
    barb = state["heroes"]["barbarian"]
    barb["x"], barb["y"] = 3, 15
    barb["mineGold"] = 1000

    # d20=2 + acc=0 = 2; normally misses Eva 10, but hits Eva 1 when carrying mineGold!
    prev = dice.set_rng(_FixedRng(d20=2, d6=3))
    try:
        res = spells.cast_dread_spell(state, q1, "c1", "Ball of Flame", "barbarian", {"id": "z1", "ts": 1})
    finally:
        dice.set_rng(prev)
    assert res["evasion"] == 1
    assert res["hit"] is True
    assert res["damage"] == 6


def test_two_monsters_casting_escape_in_one_turn_both_preserved():
    state, q1 = _fresh_state()
    state["phase"] = "zargon"
    state["active"] = None
    q_copy = {**q1, "escapeTo": [12, 9], "monsters": list(q1.get("monsters", []))}
    _place_orc(state, "e1", x=4, y=15, hp=1, maxHp=6, spells={"Escape": 1})
    _place_orc(state, "e2", x=4, y=16, hp=1, maxHp=6, spells={"Escape": 1})

    out = tactics.play_turn(state, q_copy, {"id": "z1", "ts": 1})
    qmons = {m["id"]: m for m in out.get("questMonsters", [])}
    assert "e1" in qmons and "e2" in qmons
    assert "e1" not in state["monsters"] and "e2" not in state["monsters"]


def test_events_place_monster_respects_max_hp_override():
    state, q1 = _fresh_state()
    ctx = events.Ctx(state=state, quest=q1, letter="A", hero="barbarian", fx={"id": "s1", "ts": 1}, rev=1, now=1)
    events._place_monster({"monster": {"id": "boss1", "t": "orc", "x": 4, "y": 15, "hp": 3, "maxHp": 10}}, ctx)
    assert state["monsters"]["boss1"]["hp"] == 3
    assert state["monsters"]["boss1"]["maxHp"] == 10


def test_elixir_of_life_syncs_body_and_request_words_has_traps_and_secrets():
    state, q1 = _fresh_state()
    dwarf = state["heroes"]["dwarf"]
    dwarf["hp"] = 0
    dwarf["body"] = 0
    dwarf["alive"] = False
    state.setdefault("items", {})["barbarian"] = ["Elixir of Life"]

    items.use_item(state, q1, "barbarian", "Elixir of Life", "dwarf", 1, 1)
    assert dwarf["alive"] is True
    assert dwarf["hp"] == dwarf["maxHp"]
    assert dwarf["body"] == dwarf["maxHp"]
    assert "traps_and_secrets" in zargon.REQUEST_WORDS
