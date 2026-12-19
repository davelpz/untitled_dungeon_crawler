"""M7: checking a transcribed quest file, and the overlay drawing."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from hqgm.quests import overlay_svg, validate

QUEST = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))


def test_quest_1_is_valid():
    assert validate(QUEST) == []


@pytest.mark.parametrize("break_it, expect", [
    (lambda q: q["doors"].append({"x": 2, "y": 15, "d": "V", "key": "V:2:15"}), "not on a wall"),
    (lambda q: q["doors"].append({"x": 3, "y": 4, "d": "H", "key": "H:3:5"}), "key does not match"),
    (lambda q: q["monsters"].append(dict(q["monsters"][0], id="sk9", x=0, y=0)), "solid rock"),
    (lambda q: q["monsters"].append(dict(q["monsters"][0])), "used twice"),
    (lambda q: q["monsters"].append(dict(q["monsters"][0], id="dr1", t="dragon", x=2, y=16)), "unknown type"),
    (lambda q: q["letters"].update(F=[2, 16]), "letter F has no note"),
    (lambda q: q["notes"].update(Z={"kind": "treasure", "text": "x"}), "note Z has no letter"),
    (lambda q: q["furniture"].append({"id": "f9", "t": "table", "x": 4, "y": 16, "w": 2, "h": 1}), "inside one room"),
    (lambda q: q["monsters"].append(dict(q["monsters"][0], id="sk9", x=10, y=1)), "overlaps"),
    (lambda q: q.pop("wandering"), "missing field 'wandering'"),
])
def test_mistakes_are_caught(break_it, expect):
    q = copy.deepcopy(QUEST)
    break_it(q)
    assert any(expect in p for p in validate(q)), validate(q)


def test_overlay_draws_every_piece():
    svg = overlay_svg(QUEST)
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    for m in QUEST["monsters"]:
        assert f">{m['id']}<" in svg
    assert svg.count('fill="#8b5a2b"') >= len(QUEST["doors"])


# ----- Quest 2: The Rescue of Sir Ragnar (Quest Book page 7) -----

from hqgm.rules import Illegal  # noqa: E402
from hqgm.rules import zargon as rz  # noqa: E402
from hqgm.rules.intents import new_game  # noqa: E402
from hqgm.rules.search import resolve_request  # noqa: E402

Q2 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest2.json").read_text(encoding="utf-8"))


def test_quest_2_is_valid_and_starts_in_the_central_room():
    assert validate(Q2) == []
    s = new_game(Q2)
    assert s["board"]["name"] == "The Rescue of Sir Ragnar" and s["rooms"] == {"K": True}
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (10, 7)
    assert "f3" in s["furniture"] and s["furniture"]["f3"]["t"] == "rack"      # the rack in the stairway room


def test_quest_2_trapped_chest_stings_once_then_is_empty():
    s = new_game(Q2)
    before_d = s["heroes"]["dwarf"]["hp"]
    before_e = s["heroes"]["elf"]["hp"]
    s["heroes"]["dwarf"].update(x=2, y=12)
    s["requests"] = [{"hero": "dwarf", "kind": "treasure", "round": 1, "x": 2, "y": 12}]
    out, _ = resolve_request(s, Q2, None, None, None, 5, 0, {"id": "s5", "ts": 0})
    assert out["trapSprung"] == {"damage": 1, "poison": True}
    assert s["heroes"]["dwarf"]["hp"] == before_d - 1 and s["heroes"]["dwarf"]["poisonDamage"] == 1
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 2, "y": 12}]
    out, _ = resolve_request(s, Q2, None, None, None, 6, 0, {"id": "s6", "ts": 0})
    assert "trapSprung" not in out and s["heroes"]["elf"]["hp"] == before_e


def test_quest_2_alarm_reveals_everything_and_opens_the_doors():
    s = new_game(Q2)
    out = rz.trigger_event(s, Q2, "X", 9, 0)
    assert len(out["revealed"]) == 21 and out["ally"]["name"] == "Sir Ragnar"
    assert all(v == "open" for v in s["doors"].values()) and len(s["doors"]) == 10
    assert "H:8:13" not in s["doors"]                                          # the secret door stays secret
    assert s["note"]["title"] == "Alarm!"
    with pytest.raises(Illegal, match="already happened"):
        rz.trigger_event(s, Q2, "X", 10, 0)
    with pytest.raises(Illegal, match="not an event"):
        rz.trigger_event(new_game(Q2), Q2, "A", 9, 0)


# ----- Quest 3: Lair of the Orc Warlord (Quest Book page 9) -----

Q3 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest3.json").read_text(encoding="utf-8"))


def test_quest_3_is_valid_with_ulag_and_starts_in_room_e():
    assert validate(Q3) == []
    ulag = next(m for m in Q3["monsters"] if m["id"] == "ulag")
    assert ulag["name"] == "Ulag" and ulag["hp"] >= 10 and ulag["power"] >= 3
    s = new_game(Q3)
    assert s["rooms"] == {"E": True} and (s["heroes"]["wizard"]["x"], s["heroes"]["wizard"]["y"]) == (10, 2)


def test_quest_3_staff_from_the_armory_is_a_weapon_the_finder_can_use_and_keep():
    from hqgm.rules import campaign as camp
    s = new_game(Q3)
    s["heroes"]["elf"].update(x=2, y=3)
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 2, "y": 3}]
    out, _ = resolve_request(s, Q3, None, None, None, 5, 0, {"id": "s5", "ts": 0})
    assert out["items"] == ["Staff"] and "Staff" in s["items"]["elf"]
    c = camp.new_campaign()
    camp.end_quest(c, s, Q3, "won")
    assert "Staff" in c["heroes"]["elf"]["backpack"]


# ----- Quest 4: Prince Magnus' Gold (Quest Book page 11) -----

from hqgm.rules.intents import pick_up, roll_move, step  # noqa: E402
from hqgm.rules.items import give_item  # noqa: E402
from hqgm.rules.reveal import reveal_room  # noqa: E402

Q4 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest4.json").read_text(encoding="utf-8"))


def q4_at_the_chests(hero="barbarian", at=(11, 8)):
    s = new_game(Q4)
    reveal_room(s, Q4, "K")
    s["monsters"] = {}                                        # the guards are dealt with
    s["heroes"][hero].update(x=at[0], y=at[1])
    return s


def test_quest_4_is_valid_and_starts_in_room_u():
    assert validate(Q4) == []
    s = new_game(Q4)
    assert s["rooms"] == {"U": True} and next(m for m in Q4["monsters"] if m["id"] == "gulthor")["name"] == "Gulthor"
    assert all(f.get("carry") for f in q4_at_the_chests()["furniture"].values() if f["t"] == "chest")


def test_carrying_a_chest_one_at_a_time_with_one_red_die():
    s = q4_at_the_chests()
    pick_up(s, Q4, "f2")                                      # the chest at 10,8, right beside the Barbarian
    h = s["heroes"]["barbarian"]
    assert h["carrying"] == "Royal Chest" and s["items"]["barbarian"] == ["Royal Chest"]
    assert "f2" not in s["furniture"] and s["furnitureGone"] == ["f2"]
    h.update(x=11, y=9)
    with pytest.raises(Illegal, match="one at a time"):
        pick_up(s, Q4, "f3")
    assert roll_move(s) == [h["movement"] // 2]               # halved movement while carrying a heavy chest
    s["turn"]["moveLeft"] = 2
    h.update(x=11, y=8)
    step(s, Q4, (10, 8), last=True)                           # the square the chest stood on is free now


def test_a_chest_can_change_hands_and_is_not_kept_after_the_quest():
    from hqgm.rules import campaign as camp
    s = q4_at_the_chests()
    pick_up(s, Q4, "f2")
    s["heroes"]["dwarf"]["carrying"] = "Royal Chest"
    with pytest.raises(Illegal, match="already carries"):
        give_item(s, "barbarian", "dwarf", "Royal Chest")
    del s["heroes"]["dwarf"]["carrying"]
    give_item(s, "barbarian", "dwarf", "Royal Chest")
    assert s["heroes"]["dwarf"]["carrying"] == "Royal Chest" and "carrying" not in s["heroes"]["barbarian"]
    c = camp.new_campaign()
    camp.end_quest(c, s, Q4, "won")                     # the King's 240 gold reward, shared (issue #39)
    assert "Royal Chest" not in c["heroes"]["dwarf"]["items"] and c["heroes"]["dwarf"]["gold"] == 60


# ----- Quest 5: Melar's Maze (Quest Book page 13): the first quest on the event vocabulary (issue #6) -----

from hqgm.rules import effects as fx_  # noqa: E402
from hqgm.rules import events  # noqa: E402
from hqgm.rules.figures import blocker_at  # noqa: E402
from hqgm.rules.intents import open_door  # noqa: E402

Q5 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest5.json").read_text(encoding="utf-8"))
FX5 = {"id": "s5", "ts": 0}


def search(s: dict, hero: str, x: int, y: int, kind: str = "treasure") -> dict:
    s["heroes"][hero].update(x=x, y=y)
    s["requests"] = [{"hero": hero, "kind": kind, "round": 1, "x": x, "y": y}]
    out, _ = resolve_request(s, Q5, None, None, None, 7, 0, FX5)
    return out


def test_quest_5_is_valid_and_starts_on_the_stairs_in_room_a():
    assert validate(Q5) == []
    s = new_game(Q5)
    assert s["rooms"] == {"A": True} and (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (3, 1)


def test_quest_5_gargoyle_is_a_statue_until_the_door_to_the_next_room_opens():
    s = new_game(Q5)
    s["heroes"]["barbarian"].update(x=2, y=11)                 # room L, beside the gargoyle's room door
    reveal_room(s, Q5, "L")
    assert s["monsters"]["ga1"]["statue"] == "asleep" and fx_.damage_monster(s, "ga1", 3, "Test") == 0
    s["heroes"]["barbarian"].update(x=3, y=13)
    open_door(s, Q5, "H:3:14", check_turn=False)
    events.check(s, Q5, FX5, 6, 0)
    assert s["monsters"]["ga1"]["statue"] == "awake" and "B" in s["notesTaken"]


def test_quest_5_melars_key_reveals_the_secret_door_a_search_never_finds():
    s = new_game(Q5)
    reveal_room(s, Q5, "C")
    assert search(s, "elf", 3, 7, "secret")["found"] == []     # "they find nothing on either side of the wall"
    assert "V:5:7" not in s["doors"]
    assert blocker_at(s, Q5, 4, 7) == "furniture"               # the throne stands in front of the door
    out = search(s, "elf", 3, 7)
    assert out["effects"][1]["secretDoor"] == "V:5:7" and s["doors"]["V:5:7"] == "closed"
    # "the throne slides sideways": it moves off the square in front of the door, on the boards and for the rules
    assert out["effects"][0] == {"do": "moveFurniture", "furniture": "f1", "x": 4, "y": 8}
    assert (s["furniture"]["f1"]["x"], s["furniture"]["f1"]["y"]) == (4, 8)
    assert blocker_at(s, Q5, 4, 7) is None and blocker_at(s, Q5, 4, 8) == "furniture"


def test_quest_5_the_throne_slides_the_other_way_when_a_hero_stands_where_it_would_go():
    s = new_game(Q5)
    reveal_room(s, Q5, "C")
    s["heroes"]["dwarf"].update(x=4, y=8)
    out = search(s, "elf", 3, 7)
    assert out["effects"][0]["y"] == 6 and s["furnitureMoved"] == {"f1": {"x": 4, "y": 6}}


def test_quest_5_gas_chest_costs_two_body_then_gives_144_gold_and_the_talisman_is_in_the_laboratory():
    s = new_game(Q5)
    before = s["heroes"]["dwarf"]["hp"]
    out = search(s, "dwarf", 2, 17)
    assert out["trapSprung"]["damage"] == 2 and out["gold"] == 144 and s["heroes"]["dwarf"]["hp"] == before - 2
    assert "alreadyTaken" in search(s, "dwarf", 2, 16)          # "there is no other treasure in this room"
    search(s, "wizard", 11, 8)
    assert "Talisman of Lore" in s["items"]["wizard"]


# ----- Quest 6: Legacy of the Orc Warlord (equipment taken, issue #41; escape, #38) -----

from hqgm import cards  # noqa: E402
from hqgm import deck as deckmod  # noqa: E402
from hqgm.rules import ending  # noqa: E402
from hqgm.rules.intents import request  # noqa: E402

Q6 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest6.json").read_text(encoding="utf-8"))


def q6_search(s: dict, hero: str, x: int, y: int) -> dict:
    s["active"], s["turn"]["hero"] = hero, hero
    s["heroes"][hero].update(x=x, y=y)
    s["requests"] = [{"hero": hero, "kind": "treasure", "round": 1, "x": x, "y": y}]
    out, _ = resolve_request(s, Q6, deckmod.new_deck(6), None, None, 7, 0, FX5)
    return out


def test_quest_6_is_valid_and_the_heroes_start_robbed_in_the_cell():
    assert validate(Q6) == []
    s = new_game(Q6)
    assert {(h["x"], h["y"]) for h in s["heroes"].values()} == {(5, 10), (6, 10), (5, 11), (6, 11)}
    assert s["rooms"] == {"M": True}
    assert all(h["taken"] and h["weapon"] is None and not any(h["slots"].values()) for h in s["heroes"].values())
    assert Q6["escape"] is True and Q6["win"] == {}


def test_quest_6_no_treasure_in_the_cell():
    s = new_game(Q6)
    with pytest.raises(Illegal, match="cannot search for treasure"):
        request(s, "treasure", quest=Q6)


def test_quest_6_the_cupboard_holds_the_equipment_and_each_hero_collects_it_in_room_a():
    s = new_game(Q6)
    out = q6_search(s, "elf", 2, 2)
    assert out["effects"][0]["equipmentFound"] == "A" and "taken" not in s["heroes"]["elf"]
    assert s["heroes"]["elf"]["weapon"] and s["heroes"]["wizard"].get("taken")
    s["heroes"]["wizard"].update(x=3, y=3)
    events.check(s, Q6, FX5, 8, 0)
    assert "taken" not in s["heroes"]["wizard"]
    assert q6_search(s, "dwarf", 2, 3).get("alreadyTaken")


def test_quest_6_grak_knows_three_dread_spells_and_leaves_his_cloak_to_the_wizard():
    s = new_game(Q6)
    reveal_room(s, Q6, "P")
    grak = s["monsters"]["grak"]
    assert grak["name"] == "Grak" and grak["hp"] >= 10 and grak["power"] >= 2
    assert grak["spells"] == {"Fear": 1, "Sleep": 1, "Tempest": 1}
    s["dead"].append("grak")
    s["killedBy"] = {"grak": "barbarian"}
    del s["monsters"]["grak"]
    events.check(s, Q6, FX5, 8, 0)
    assert [cards.norm(i) for i in s["items"]["wizard"]] == [cards.norm("Wizard's Cloak")]


def test_quest_6_a_search_by_the_stairs_draws_from_the_deck_and_the_stairway_is_the_way_out():
    s = new_game(Q6)
    assert "card" in q6_search(s, "barbarian", 7, 14)          # note B is a rule, not treasure
    for hid in s["heroes"]:
        ending.escape(s, hid)
    assert ending.outcome(s, Q6)["outcome"] == "won"


# ----- Quest 7: The Lost Wizard (the stone potion, issue #43) -----

from hqgm.rules import effects  # noqa: E402
from hqgm.rules.items import use_item  # noqa: E402

Q7 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest7.json").read_text(encoding="utf-8"))
FLASK = "Flask of Purple Liquid"


def q7_search(s: dict, hero: str, x: int, y: int) -> dict:
    s["active"], s["turn"]["hero"] = hero, hero
    s["heroes"][hero].update(x=x, y=y)
    s["requests"] = [{"hero": hero, "kind": "treasure", "round": 1, "x": x, "y": y}]
    out, _ = resolve_request(s, Q7, deckmod.new_deck(7), None, None, 7, 0, FX5)
    return out


def test_quest_7_is_valid_and_its_dread_warriors_are_stone():
    assert validate(Q7) == []
    s = new_game(Q7)
    assert {(h["x"], h["y"]) for h in s["heroes"].values()} == {(7, 4), (8, 4), (7, 5), (8, 5)}
    dws = [m for m in Q7["monsters"] if m["t"] == "dread_warrior"]
    assert len(dws) == 4 and all(m["armor"] == 4 for m in dws)
    wardoz = next(m for m in Q7["monsters"] if m["id"] == "wardoz")
    assert (wardoz["t"], wardoz["name"]) == ("zombie", "Wardoz") and Q7["wandering"] == "mummy"


def test_quest_7_the_trapped_chest_stings_then_gives_a_flask_whose_effect_stays_secret():
    s = new_game(Q7)
    hp = s["heroes"]["dwarf"]["hp"]
    out = q7_search(s, "dwarf", 8, 14)
    assert out["trapSprung"] == {"damage": 2, "poison": True} and s["heroes"]["dwarf"]["hp"] == hp - 2
    assert s["items"]["dwarf"] == [FLASK] and s["questItems"] == [FLASK]
    assert "stone" not in json.dumps(s) and "purple liquid" in s["note"]["text"]


def test_quest_7_drinking_the_flask_turns_the_hero_to_stone_for_five_turns():
    s = new_game(Q7)
    q7_search(s, "dwarf", 8, 14)
    use_item(s, Q7, "dwarf", FLASK, None, 8, 0)
    assert effects.get(s["heroes"]["dwarf"], "stone")[0]["turns"] == 5
    assert s["active"] != "dwarf" and s["note"]["title"] == "A terrible taste"


def test_quest_7_borins_armor_in_the_weapons_room_and_wardoz_guards_his_gold():
    s = new_game(Q7)
    assert q7_search(s, "barbarian", 23, 16)["items"] == [cards.find("Borin's Armor")["name"]]
    assert q7_search(s, "elf", 16, 16)["waitingFor"] == ["wardoz"]
    s["dead"].append("wardoz")
    out = q7_search(s, "elf", 16, 16)
    assert out["gold"] == 144 and "papers" in s["note"]["text"]


def test_quest_7_is_won_once_wardoz_is_destroyed_and_everyone_is_home():
    s = new_game(Q7)
    assert ending.outcome(s, Q7) is None
    s["dead"].append("wardoz")
    assert ending.outcome(s, Q7)["outcome"] == "won"
    assert Q7["reward"]["gold"] == 100 and not Q7["reward"].get("split")


# ----- Quest 8: The Fire Mage -----

from hqgm.rules.spells import cast_dread_spell, cast_hero_spell  # noqa: E402

Q8 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest8.json").read_text(encoding="utf-8"))


def test_quest_8_is_valid_and_balur_is_a_dread_sorcerer_with_his_own_spells():
    assert validate(Q8) == []
    s = new_game(Q8)
    assert {(h["x"], h["y"]) for h in s["heroes"].values()} == {(21, 7), (22, 7), (21, 8), (22, 8)}
    balur = next(m for m in Q8["monsters"] if m["id"] == "balur")
    assert (balur["t"], balur["name"], balur["immune"]) == ("dread_sorcerer", "Balur", ["Fire"])
    assert balur["spells"] == dict.fromkeys(("Ball of Flame", "Firestorm", "Tempest", "Summon Orcs", "Fear", "Escape"), 1)
    assert Q8["escapeTo"] == [12, 9] and Q8["wandering"] == "abomination"
    counts = {t: sum(m["t"] == t for m in Q8["monsters"]) for t in ("zombie", "mummy", "skeleton", "orc")}
    assert counts == {"zombie": 5, "mummy": 2, "skeleton": 11, "orc": 6}


def test_quest_8_the_chest_holds_150_gold_and_the_wand_of_magic_once():
    s = new_game(Q8)
    s["dead"] += ["or1", "or2"]
    out = q8_search(s, "dwarf", 22, 10)
    assert out["gold"] == 150 and out["items"] == ["Wand of Magic"]
    assert not q8_search(s, "elf", 23, 10).get("items")


def q8_search(s: dict, hero: str, x: int, y: int) -> dict:
    s["active"], s["turn"]["hero"] = hero, hero
    s["heroes"][hero].update(x=x, y=y)
    s["monsters"] = {}
    s["requests"] = [{"hero": hero, "kind": "treasure", "round": 1, "x": x, "y": y}]
    out, _ = resolve_request(s, Q8, deckmod.new_deck(8), None, None, 8, 0, FX5)
    return out


def test_quest_8_fire_does_not_touch_balur_and_escape_takes_him_to_the_middle_room():
    s = new_game(Q8)
    s["active"], s["turn"]["hero"] = "wizard", "wizard"
    s["heroes"]["wizard"].update(x=4, y=3)
    reveal_room(s, Q8, "A")
    assert s["monsters"]["balur"]["immune"] == ["Fire"]
    hp = s["monsters"]["balur"]["hp"]
    with pytest.raises(Illegal, match="no Fire magic"):
        cast_hero_spell(s, Q8, "wizard", "Fireball", "balur", FX5)
    assert s["monsters"]["balur"]["hp"] == hp
    s.update(phase="zargon", active=None, turn=None, zargonDone=False)
    out = cast_dread_spell(s, Q8, "balur", "Escape", None, FX5)
    hidden = next(m for m in out["questMonsters"] if m["id"] == "balur")
    assert (hidden["x"], hidden["y"]) == (12, 9) and hidden["spells"]["Escape"] == 1 and "balur" not in s["monsters"]


def test_quest_8_is_won_once_balur_is_destroyed_and_each_survivor_is_paid():
    s = new_game(Q8)
    assert ending.outcome(s, Q8) is None
    s["dead"].append("balur")
    assert ending.outcome(s, Q8)["outcome"] == "won"
    assert Q8["reward"] == {"gold": 100, "when": {"killed": ["balur"]}, "condition": "Balur is destroyed"}


def test_quest_8_claude_is_shown_balurs_spells_left_and_his_note_on_zargons_turn():
    """Playtest (Dave, 10 Dec 2026): Balur had many Zargon turns and never cast a spell, Escape included, because
    get_situation did not say he had any. It now lists a quest monster's spells left, its immunities and its quest
    note, whose tactics line tells Zargon to escape once Balur is wounded or a hero is next to him."""
    s = new_game(Q8)
    s["heroes"]["wizard"].update(x=4, y=3)
    reveal_room(s, Q8, "A")
    s.update(phase="zargon", active=None, turn=None, zargonDone=False)
    sit = rz.situation(s, Q8)
    balur = next(m for m in sit["monsters"] if m["id"] == "balur")
    assert balur["spellsLeft"] == ["Ball of Flame", "Firestorm", "Tempest", "Summon Orcs", "Fear", "Escape"]
    assert balur["immune"] == ["Fire"] and balur["questNote"]["letter"] == "B"
    assert "cast Escape as soon as he is wounded" in balur["questNote"]["text"]
    assert "Dread spells left: Ball of Flame" in sit["summary"] and "Quest note B:" in sit["summary"]
    cast_dread_spell(s, Q8, "balur", "Fear", "wizard", FX5)
    assert "Fear" not in rz.spells_left(s, "balur")
    orc = next(m for m in sit["monsters"] if m["t"] == "orc") if any(m["t"] == "orc" for m in sit["monsters"]) else None
    assert orc is None or "spellsLeft" not in orc                     # a plain monster has no spell list


# ----- Quest 9: Race Against Time -----

Q9 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest9.json").read_text(encoding="utf-8"))


def q9_search(s: dict, hero: str, x: int, y: int) -> dict:
    s["active"], s["turn"]["hero"] = hero, hero
    s["heroes"][hero].update(x=x, y=y)
    s["monsters"] = {}
    s["requests"] = [{"hero": hero, "kind": "treasure", "round": 1, "x": x, "y": y}]
    out, _ = resolve_request(s, Q9, deckmod.new_deck(9), None, None, 9, 0, FX5)
    return out


def test_quest_9_is_valid_and_the_heroes_start_in_the_room_with_three_doors():
    assert validate(Q9) == []
    s = new_game(Q9)
    assert {(h["x"], h["y"]) for h in s["heroes"].values()} == {(19, 15), (20, 15), (19, 16), (20, 16)}
    assert s["rooms"] == {"U": True}
    doors = {d["key"] for d in Q9["doors"]}
    assert {"H:19:14", "V:18:16", "V:21:16"} <= doors               # the three doors of the parchment
    assert {d["key"] for d in Q9["secretDoors"]} == {"V:7:11", "H:19:18"}
    assert Q9["escape"] is True and Q9["win"] == {} and Q9["wandering"] == "abomination"
    counts = {t: sum(m["t"] == t for m in Q9["monsters"]) for t in ("orc", "goblin", "dread_warrior", "abomination")}
    assert counts == {"orc": 10, "goblin": 10, "dread_warrior": 2, "abomination": 2}


def test_quest_9_two_chests_hold_200_gold_and_the_gas_chest_holds_the_elixir_of_life():
    s = new_game(Q9)
    assert q9_search(s, "barbarian", 6, 11)["gold"] == 200
    hp = s["heroes"]["dwarf"]["hp"]
    out = q9_search(s, "dwarf", 7, 11)
    assert out["trapSprung"]["damage"] == 3 and s["heroes"]["dwarf"]["hp"] == hp - 3
    assert out["items"] == ["Elixir of Life"]
    assert not q9_search(s, "elf", 8, 12).get("items")             # found once


def test_quest_9_is_won_when_every_surviving_hero_has_escaped_by_the_stairs():
    s = new_game(Q9)
    assert ending.outcome(s, Q9) is None
    for hid in s["heroes"]:
        ending.escape(s, hid)
    assert ending.outcome(s, Q9)["outcome"] == "won"


from hqgm.rules import turns  # noqa: E402


def test_the_last_hero_escaping_leaves_the_quest_for_claude_to_end():
    """Dave, 10 Dec 2026: when every hero has escaped, play stops (phase "over") with the quest won and waiting for
    Claude's end_quest; the log does not say the heroes fell."""
    s = new_game(Q9)
    for hid in s["heroes"]:
        ending.escape(s, hid)
    ending.check(s, Q9)
    turns.end_turn(s)
    assert s["phase"] == "over" and s["questOver"]["outcome"] == "won"
    assert s["log"][-1]["m"] == "Every hero has left the board."
    assert rz.next_step(s)["do"] == "end_quest"
