"""Equipment taken until found (Quest 6, hqgm/rules/equipment.py): heroes start robbed with empty active
slots and empty Backpack, cast no spells and use no items; searching the cupboard room finds the kit, and
each hero collects theirs by entering that room."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from rigs import FX, orc

from hqgm import roster
from hqgm.actions import apply_action
from hqgm.rules import Illegal, events
from hqgm.rules import campaign as camp
from hqgm.rules.intents import new_game
from hqgm.rules.items import use_item
from hqgm.rules.options import death_saves, hero_options, turn_options
from hqgm.rules.search import resolve_request
from hqgm.rules.spells import cast_hero_spell

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))


def robbed_quest() -> dict:
    q = copy.deepcopy(Q1)
    q["equipmentTaken"] = {"attack": 1, "defend": 2}
    q["start"] = [[5, 14], [6, 14], [5, 15], [6, 15]]
    q["notes"]["B"] = {"kind": "treasure", "once": True, "text": "The heroes' equipment is in the cupboard.",
                       "do": [{"do": "findEquipment"}]}
    return q


Q = robbed_quest()


def kitted_campaign() -> dict:
    c = camp.new_campaign()
    c["heroes"]["barbarian"]["slots"].update(mainHand="Broadsword", body="Chainmail", accessory="Ring of Protection")
    c["heroes"]["barbarian"]["backpack"] = ["Potion of Healing"]
    c["heroes"]["barbarian"]["items"] = ["Potion of Healing"]
    return c


def started(campaign: dict | None = None) -> dict:
    s = new_game(Q)
    if campaign:
        camp.apply_to_state(s, Q, campaign)
    return s


def search_at(s: dict, hero: str, x: int, y: int) -> dict:
    s["active"] = hero
    s["turn"]["hero"] = hero
    s["heroes"][hero].update(x=x, y=y)
    s["requests"] = [{"hero": hero, "kind": "treasure", "round": 1, "x": x, "y": y}]
    out, _ = resolve_request(s, Q, None, None, None, 5, 0, FX)
    return out


def test_every_hero_starts_robbed_with_empty_slots_and_base_stats():
    s = started(kitted_campaign())
    b = s["heroes"]["barbarian"]
    base = roster.hero("barbarian")
    assert b["weapon"] is None and not any(b["slots"].values())
    assert s["items"]["barbarian"] == []
    assert (b["hp"], b["maxHp"], b["accuracy"], b["power"], b["evasion"], b["armor"]) == (
        base["hp"], base["hp"], base["accuracy"], base["power"], base["evasion"], base["armor"])
    assert b["taken"]["slots"]["mainHand"] == "Broadsword"
    assert b["taken"]["items"] == ["Potion of Healing"]
    assert all(h.get("taken") and h["weapon"] is None for h in s["heroes"].values())


def test_without_a_campaign_the_starter_weapons_are_taken_too():
    s = started()
    assert s["heroes"]["dwarf"]["weapon"] is None
    assert s["heroes"]["dwarf"]["taken"]["slots"]["mainHand"] == roster.hero("dwarf")["weapon"]


def test_other_quests_leave_the_kit_alone():
    s = new_game(Q1)
    camp.apply_to_state(s, Q1, kitted_campaign())
    assert s["heroes"]["barbarian"]["weapon"] == "Broadsword" and "taken" not in s["heroes"]["barbarian"]


def test_no_spells_and_no_items_while_robbed():
    s = started(kitted_campaign())
    s["active"] = "wizard"
    s["turn"]["hero"] = "wizard"
    with pytest.raises(Illegal, match="cannot cast spells until they collect"):
        cast_hero_spell(s, Q, "wizard", "Courage", "wizard", FX)
    s["items"]["barbarian"].append("Potion of Strength")
    with pytest.raises(Illegal, match="cannot use any equipment"):
        use_item(s, Q, "barbarian", "Potion of Strength", None, 5, 0)


def test_the_board_offers_no_spells_items_or_weapons():
    s = started(kitted_campaign())
    s["items"]["barbarian"].append("Potion of Strength")
    opts = hero_options(s)
    assert opts["heroes"]["barbarian"]["taken"] is True
    assert [i["use"] for i in opts["heroes"]["barbarian"]["items"]] == [False]
    s["active"] = "wizard"
    s["turn"]["hero"] = "wizard"
    assert turn_options(s)["canCast"] is False
    s["active"], s["turn"]["hero"] = "barbarian", "barbarian"
    s["monsters"] = {"or1": orc("or1", 5, 13)}
    assert turn_options(s)["attacks"]["or1"][0]["weapon"] == "fists"


def test_no_saves_at_the_moment_of_death_without_equipment():
    s = started(kitted_campaign())
    s["heroes"]["barbarian"].update(hp=0, alive=False)
    s["dying"] = ["barbarian"]
    assert death_saves(s) == []


def test_a_robbed_hero_fights_unarmed(rig):
    rig(reds=(18, 4, 4))
    s = started(kitted_campaign())
    s["monsters"] = {"or1": orc("or1", 5, 13)}
    s["seenM"] = ["or1"]
    apply_action(s, Q, "attack", {"monster": "or1"}, FX)
    assert s["fx"]["ev"][0]["weapon"] == "fists"


def test_searching_the_cupboard_room_finds_it_and_the_searcher_collects_at_once():
    s = started(kitted_campaign())
    out = search_at(s, "barbarian", 17, 15)
    assert out["effects"][0]["collected"] == ["barbarian"] and s["equipmentRoom"] == "R"
    b = s["heroes"]["barbarian"]
    kit = camp.hero_stats("barbarian", kitted_campaign()["heroes"]["barbarian"])
    assert "taken" not in b and b["weapon"] == "Broadsword"
    assert (b["accuracy"], b["power"], b["evasion"], b["armor"]) == (
        kit["accuracy"], kit["power"], kit["evasion"], kit["armor"])
    assert s["items"]["barbarian"] == ["Potion of Healing"]
    assert all(h.get("taken") for hid, h in s["heroes"].items() if hid != "barbarian")


def test_each_other_hero_collects_theirs_on_entering_the_room():
    s = started(kitted_campaign())
    search_at(s, "barbarian", 17, 15)
    s["heroes"]["wizard"].update(x=13, y=14)
    events.check(s, Q, FX, 5, 0)
    assert s["heroes"]["wizard"].get("taken")
    s["heroes"]["wizard"].update(x=17, y=14)
    events.check(s, Q, FX, 5, 0)
    w = s["heroes"]["wizard"]
    assert "taken" not in w and w["weapon"] == "Staff"
    s["active"], s["turn"]["hero"] = "wizard", "wizard"
    cast_hero_spell(s, Q, "wizard", "Courage", "wizard", FX)


def test_uncollected_kit_still_goes_home_at_end_quest():
    c = kitted_campaign()
    s = started(c)
    camp.end_quest(c, s, Q, "won")
    assert c["heroes"]["barbarian"]["slots"]["mainHand"] == "Broadsword"
    assert c["heroes"]["barbarian"]["slots"]["body"] == "Chainmail"
    assert "Potion of Healing" in c["heroes"]["barbarian"]["backpack"]
