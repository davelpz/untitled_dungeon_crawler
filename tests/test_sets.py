"""Game sets (data/sets.json, hqgm/sets.py; issue #66): what each set brings, what a campaign has turned on, and
that what the server offers follows the campaign's sets."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from hqgm import cards, roster, sets
from hqgm.changes import ensure_quest
from hqgm.rules import Illegal
from hqgm.rules import campaign as camp
from hqgm.server import card_files
from hqgm.store import DocStore

ROOT = Path(__file__).resolve().parents[1]


def test_every_hero_and_monster_type_belongs_to_exactly_one_set():
    heroes = json.loads((ROOT / "data" / "heroes.json").read_text(encoding="utf-8"))["heroes"]
    monsters = json.loads((ROOT / "data" / "monsters.json").read_text(encoding="utf-8"))["monsters"]
    for h in heroes:
        assert sum(h["id"] in sets.get(s)["heroes"] for s in sets.ids()) == 1, h["id"]
    for m in monsters:
        assert sum(m["id"] in sets.get(s)["monsters"] for s in sets.ids()) == 1, m["id"]
    listed = [x for s in sets.ids() for x in sets.get(s)["heroes"] + sets.get(s)["monsters"]]
    assert set(listed) == {h["id"] for h in heroes} | {m["id"] for m in monsters}     # no set names a stranger


def test_the_base_game_is_a_set_with_its_quest_book_in_data_quests_base():
    assert sets.ids()[0] == sets.BASE and sets.quest_books() == ["base"]
    assert sets.quest_file("base", 1) == ROOT / "data" / "quests" / "base" / "quest1.json"
    assert sets.quest_file("base", 1).exists()
    assert sets.quest_book_title("base") == "The Quest Book"
    assert not list((ROOT / "data" / "quests").glob("quest*.json"))      # every quest file is in a book's folder


def test_cards_in_play_follow_the_sets():
    broadsword = cards.find("Broadsword", "armory")
    assert cards.in_play(broadsword) and cards.in_play(broadsword, ["base"])
    assert not cards.in_play(broadsword, [])
    future_card = {"name": "Future Card", "year": 2022}
    assert not cards.in_play(future_card) and sets.set_of_card(future_card) is None


def test_the_board_gets_the_card_pictures_of_the_campaigns_sets():
    files = card_files(["base"])
    assert "armory/broadsword-2021" in files and "treasure/hazard-2021-2" in files
    assert not any(f.endswith("-2022") or f.endswith("-2023") for f in files)
    assert card_files([]) == []


def test_a_campaigns_sets_and_default_party():
    assert sets.enabled(None) == ["base"]
    assert sets.enabled({"questBook": "base", "heroSets": ["base"]}) == ["base"]
    assert roster.default_party() == ["barbarian", "dwarf", "elf", "wizard"]
    c = camp.new_campaign(party=["elf", "wizard"])
    assert (c["questBook"], c["heroSets"], c["party"]) == ("base", ["base"], ["elf", "wizard"])
    assert list(c["heroes"]) == ["elf", "wizard"]


def test_a_new_campaigns_choices_are_checked():
    assert camp.party_refusal("base", ["base"], ["elf", "wizard"]) is None
    assert camp.party_refusal("base", ["base"], None) is None
    assert "questBook" in camp.party_refusal("kellar", ["base"], None)
    assert "heroSets" in camp.party_refusal("base", ["nope"], None)
    assert "1 to 4" in camp.party_refusal("base", ["base"], [])
    assert "1 to 4" in camp.party_refusal("base", ["base"], ["elf", "elf"])
    assert "1 to 4" in camp.party_refusal("base", ["base"], ["elf", "wizard", "dwarf", "barbarian", "elf"])
    assert "not a hero of base" in camp.party_refusal("base", ["base"], ["elf", "ragnar"])


def test_a_quest_comes_from_the_campaigns_quest_book():
    store = DocStore()
    quest = asyncio.run(ensure_quest(store, 2))
    assert quest["name"] == "The Rescue of Sir Ragnar"                    # no campaign: the base game
    store = DocStore()
    asyncio.run(store.set("campaign", {"questBook": "nope"}))
    with pytest.raises(Illegal, match="not available"):
        asyncio.run(ensure_quest(store, 2))


def test_the_armory_sells_only_the_campaigns_sets():
    c = camp.new_campaign()
    c["heroes"]["barbarian"]["gold"] = 500
    camp.buy(c, "barbarian", "Buckler")
    with pytest.raises(Illegal, match="armory has no"):
        camp.buy(c, "barbarian", "Bandolier")                              # not in GDD base armory


def test_the_new_campaign_screen_is_offered_what_the_server_accepts():
    """Issue #68: the options (hqgm.rules.campaign.new_campaign_options) list the quest books with their quest
    counts and every set's heroes with their card stats; the defaults pass party_refusal."""
    opts = camp.new_campaign_options()
    assert opts["books"][0] == {"id": "base", "title": "The Quest Book", "quests": sets.quest_count("base")}
    assert opts["books"][0]["quests"] >= 7
    base = opts["heroSets"][0]
    assert base["id"] == "base" and [h["id"] for h in base["heroes"]] == ["barbarian", "dwarf", "elf", "wizard"]
    assert base["heroes"][0] == {"id": "barbarian", "label": "Barbarian", "role": "Heavy Brawler",
                                 "hp": 14, "movement": 6, "accuracy": 2, "power": 2, "evasion": 10, "armor": 0}
    assert opts["party"] == {"min": 1, "max": 4}
    d = opts["default"]
    assert camp.party_refusal(d["questBook"], d["heroSets"], d["party"]) is None
    every = [h["id"] for s in opts["heroSets"] for h in s["heroes"]]
    assert camp.party_refusal("base", [s["id"] for s in opts["heroSets"]], every[:4]) is None

