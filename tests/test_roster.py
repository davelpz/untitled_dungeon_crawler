"""Heroes and monsters as data (issues #1 and #2): data/heroes.json, data/monsters.json, hqgm.roster.

Adding a hero or a monster type must be a data change. These tests pin down what the rules read from the
two files and that a party other than the four 2021 heroes plays.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hqgm import roster
from hqgm.rules import Illegal
from hqgm.rules import campaign as camp
from hqgm.rules.figures import mref
from hqgm.rules.intents import new_game, request
from hqgm.rules.reveal import add_monster
from hqgm.server import create_app

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))


def test_default_party_is_the_four_2021_heroes_in_turn_order():
    assert roster.default_party() == ["barbarian", "dwarf", "elf", "wizard"]
    assert roster.hero("wizard")["hp"] == 8 and roster.hero("barbarian")["weapon"] == "Shortsword"


def test_labels_schools_and_abilities_come_from_the_hero_cards():
    assert roster.hero_label("dread") == "dread"           # not a hero (an ally id): as is
    assert roster.hero_label("elf") == "Elf"
    assert roster.spell_schools("wizard") == ["Fire", "Water", "Air"]
    assert roster.spell_schools("elf") == ["Earth"] and roster.spell_schools("barbarian") == []
    assert roster.has_ability("dwarf", "disarm") and not roster.has_ability("elf", "disarm")


def test_monster_cards_names_and_tags():
    assert roster.monster_stats("orc") == {"hp": 7, "movement": 6, "accuracy": 2, "power": 2, "evasion": 10, "armor": 1}
    assert roster.monster_name({"t": "dread_warrior"}) == "Dread Warrior"
    assert roster.monster_name({"t": "gargoyle", "name": "Verag"}) == "Verag"
    assert roster.monster_stats("dread_sorcerer") == {
        "hp": 11, "movement": 6, "accuracy": 3, "power": 2, "evasion": 11, "armor": 1}
    assert {t for t in roster.monster_types() if roster.has_tag(t, "undead")} == {"skeleton", "zombie", "mummy"}
    m = roster.new_monster("mummy", "wm1", 3, 4)
    assert m == {"id": "wm1", "t": "mummy", "x": 3, "y": 4, "name": None, "hp": 10, "maxHp": 10,
                 "movement": 4, "accuracy": 2, "power": 2, "evasion": 9, "armor": 2}


def test_every_quest_monster_is_a_known_type():
    for f in sorted((ROOT / "data" / "quests" / "base").glob("quest*.json")):
        q = json.loads(f.read_text(encoding="utf-8"))
        assert "heroStats" not in q, f            # hero cards live in data/heroes.json only
        assert roster.is_monster_type(q["wandering"]) or (q["wandering"] is None and q.get("wanderingText")), f
        for m in q["monsters"]:
            assert roster.is_monster_type(m["t"]), (f, m)


def test_a_smaller_party_plays_in_its_own_order():
    s = new_game(Q1, party=["wizard", "dwarf"])
    assert s["order"] == ["wizard", "dwarf"] and list(s["heroes"]) == ["wizard", "dwarf"]
    assert s["active"] == "wizard" and s["turn"]["hero"] == "wizard"
    assert s["log"][-1]["m"].startswith("Wizard's turn")


def test_a_party_must_fit_on_the_stairway():
    with pytest.raises(Illegal, match="1 to 4 different heroes"):
        new_game(Q1, party=["barbarian", "dwarf", "elf", "wizard", "barbarian"])
    with pytest.raises(Illegal, match="1 to 4 different heroes"):
        new_game(Q1, party=["elf", "elf"])
    with pytest.raises(Illegal, match="1 to 4 different heroes"):
        new_game(Q1, party=[])


def test_only_heroes_with_spell_schools_may_ask_for_a_spell():
    s = new_game(Q1)
    with pytest.raises(Illegal, match="casts no spells .spellcasters: Elf, Wizard"):
        request(s, "spell", quest=Q1)


def test_campaign_party_and_old_saves_without_one():
    c = camp.new_campaign()
    assert c["party"] == roster.default_party() and list(c["heroes"]) == c["party"]
    assert camp.party(None) == roster.default_party()
    old = {"heroes": {"elf": camp.fresh_hero("elf"), "dwarf": camp.fresh_hero("dwarf")}}
    assert camp.party(old) == ["elf", "dwarf"]           # saved before "party": the stored order


def test_board_gets_display_data_but_no_stat_numbers(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c:
        r = c.get("/api/roster").json()
    assert r["heroes"]["dwarf"]["abilities"] == ["Dungeon Delver", "Shield Bash"] and r["heroes"]["elf"]["color"]
    assert r["monsters"]["dread_warrior"]["name"] == "Dread Warrior" and r["monsters"]["dread_warrior"]["abbr"] == "DW"
    assert r["heroes"]["wizard"]["hp"] == 8


# ----- a monster in a sentence -----

def test_a_named_monster_goes_without_the_unless_its_name_is_a_title():
    orc, balur = {"t": "orc", "name": None}, {"t": "dread_sorcerer", "name": "Balur"}
    lord = {"t": "dread_sorcerer", "name": "Witch Lord", "titled": True}
    assert [roster.the_monster(m) for m in (orc, balur, lord)] == ["the Orc", "Balur", "the Witch Lord"]
    assert [roster.The_monster(m) for m in (orc, balur, lord)] == ["The Orc", "Balur", "The Witch Lord"]


def test_no_message_puts_the_before_a_monster_name_by_hand():
    """"around the Balur" (Dave's playtest, 16 Dec 2026): messages must use the_monster / The_monster."""
    by_hand = [f"{p.name}:{n}" for p in (ROOT / "hqgm").rglob("*.py")
               for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if "he {monster_name(" in line]
    assert by_hand == []


def test_the_title_goes_with_the_monster_onto_the_board_and_into_its_animations():
    entry = next(m for m in Q1["monsters"] if m.get("name") == "Tomb Guardian")
    state = {"monsters": {}}
    add_monster(state, entry)
    assert state["monsters"][entry["id"]]["titled"] is True
    assert mref(state["monsters"][entry["id"]])["titled"] is True
    plain = next(m for m in Q1["monsters"] if m.get("name") == "Verag")
    add_monster(state, plain)
    assert "titled" not in mref(state["monsters"][plain["id"]])
