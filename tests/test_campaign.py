"""Campaign between quests (GDD v1.4): carry-over, dead heroes, 4-slot Armory, spell school picker, equipment stats."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hqgm import deck as deckmod
from hqgm import gm_tools as zg
from hqgm import roster
from hqgm.actions import act
from hqgm.rules import Illegal
from hqgm.rules import campaign as camp
from hqgm.rules.geometry import can_melee_diagonal
from hqgm.rules.intents import new_game
from hqgm.server import create_app
from hqgm.store import DocStore

ROOT = Path(__file__).resolve().parent.parent
QUEST = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))


def played_state(**heroes) -> dict:
    s = new_game(QUEST)
    for hid, kw in heroes.items():
        s["heroes"][hid].update(kw)
    return s


# ----- equipment stats -----

def test_starting_kit_matches_the_character_cards():
    c = camp.new_campaign()
    for hid in ("barbarian", "dwarf", "elf", "wizard"):
        st = camp.hero_stats(hid, c["heroes"][hid])
        base = roster.hero(hid)
        assert st["hp"] == base["hp"]
        assert st["weapon"] == base["weapon"]
        assert st["movement"] == base["movement"]


def test_armor_accessories_and_two_handed_weapons():
    ch = {
        "slots": {"mainHand": "Broadsword", "offHand": "Tower Shield", "body": "Plate Mail", "accessory": "Ring of Protection"},
        "backpack": [], "items": [], "gold": 0,
    }
    st = camp.hero_stats("barbarian", ch)
    # Barbarian base: hp 14, move 6, acc 3, pwr 2, eva 10, arm 0
    # Broadsword: +1 acc, +2 pwr; Tower Shield: +2 eva, +1 arm, -1 move; Plate Mail: -1 eva, +3 arm, -1 move; Ring: +1 eva
    assert st["accuracy"] == 4 and st["power"] == 4
    assert st["evasion"] == 12 and st["armor"] == 4 and st["movement"] == 4
    ch["slots"]["mainHand"] = "Staff"
    ch["slots"]["offHand"] = None
    st2 = camp.hero_stats("barbarian", ch)
    assert st2["diagonal"] is True


def test_diagonal_reach_respects_the_corner_rule():
    assert can_melee_diagonal({}, 2, 15, 3, 16)
    assert not can_melee_diagonal({}, 4, 17, 5, 18)


# ----- the armory -----

def test_buying_checks_gold_hero_and_slots():
    c = camp.new_campaign()
    c["heroes"]["barbarian"]["gold"] = 300
    msg = camp.buy(c, "barbarian", "Buckler")
    assert "buys Buckler for 100 gold" in msg and "(200 left)" in msg
    assert c["heroes"]["barbarian"]["slots"]["offHand"] == "Buckler"
    with pytest.raises(Illegal, match="costs 750"):
        camp.buy(c, "barbarian", "Plate Mail")
    c["heroes"]["wizard"]["gold"] = 1000
    with pytest.raises(Illegal, match="may not use"):
        camp.buy(c, "wizard", "Greataxe")
    camp.buy(c, "wizard", "Dagger")
    camp.equip(c, "wizard", "Dagger")
    assert c["heroes"]["wizard"]["slots"]["mainHand"] == "Dagger"
    assert "Staff" in c["heroes"]["wizard"]["backpack"]
    camp.buy(c, "wizard", "Potion of Defense")
    assert "Potion of Defense" in c["heroes"]["wizard"]["backpack"]


# ----- end of quest -----

def test_gold_and_treasure_carry_over_and_cooldowns_reset():
    c = camp.new_campaign()
    s = played_state(dwarf={"gold": 170}, elf={"gold": 84})
    s["items"] = {"barbarian": ["Potion of Healing"]}
    s["itemsUsed"] = {"elf": ["Potion of Strength"]}
    s["heroes"]["wizard"]["cooldowns"] = {"Fireball": 3}
    out = camp.end_quest(c, s, QUEST, "won", reward_each=50)
    assert c["heroes"]["dwarf"]["gold"] == 220 and c["heroes"]["elf"]["gold"] == 134
    assert c["heroes"]["barbarian"]["items"] == ["Potion of Healing"] and c["completed"] == [1]
    assert out["outcome"] == "won"
    nxt = new_game(QUEST)
    camp.apply_to_state(nxt, QUEST, c)
    assert nxt["heroes"]["dwarf"]["gold"] == 220 and nxt["items"]["barbarian"] == ["Potion of Healing"]
    assert not nxt["heroes"]["wizard"].get("cooldowns")
    assert camp.carried_treasure(c) == {"Potion of Healing": 1}


def test_a_dead_heros_things_go_to_a_friend_or_to_the_monsters():
    c = camp.new_campaign()
    s = played_state(elf={"alive": False, "hp": 0, "gold": 84}, wizard={"alive": False, "hp": 0, "gold": 10})
    s["items"] = {"elf": ["Potion of Healing"], "wizard": ["Wand of Magic"]}
    out = camp.end_quest(c, s, QUEST, "won", give={"elf": "dwarf"})
    assert c["heroes"]["dwarf"]["gold"] == 84 and "Shortsword" in c["heroes"]["dwarf"]["items"]
    assert "Potion of Healing" in c["heroes"]["dwarf"]["items"]
    assert c["heroes"]["elf"] == camp.fresh_hero("elf") and c["heroes"]["wizard"]["gold"] == 0
    assert c["lostArtifacts"] == ["Wand of Magic"] and out["heroes"]["wizard"]["artifactsToReturn"] == ["Wand of Magic"]
    with pytest.raises(Illegal, match="not a living hero"):
        camp.end_quest(camp.new_campaign(), played_state(elf={"alive": False}), QUEST, "won", give={"elf": "elf"})


def test_rusted_sword_stays_gone():
    c = camp.new_campaign()
    s = played_state(dwarf={"weapon": None})
    s["heroes"]["dwarf"]["slots"]["mainHand"] = None
    s["lostItems"] = {"dwarf": ["Shortsword"]}
    camp.end_quest(c, s, QUEST, "abandoned")
    assert c["heroes"]["dwarf"]["slots"]["mainHand"] is None
    assert camp.hero_stats("dwarf", c["heroes"]["dwarf"])["weapon"] is None and c["completed"] == []


# ----- the whole loop over the server -----

def test_end_quest_armory_and_next_quest_over_the_server(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c, c.websocket_connect("/ws") as ws:
        store = c.app.state.store
        c.portal.call(store.merge, "game/state", {"heroes": {"barbarian": {"gold": 300}}})
        ws.send_json({"op": "act", "id": 1, "action": "buy", "hero": "barbarian", "item": "Buckler"})
        assert "between quests" in ws.receive_json()["message"]
        res = c.portal.call(zg.end_quest, store, "won", 0, None)
        assert res["ok"], res
        ws.send_json({"op": "get", "id": 2, "path": "campaign"})
        assert ws.receive_json()["data"]["heroes"]["barbarian"]["gold"] == 300
        ws.send_json({"op": "act", "id": 3, "action": "buy", "hero": "barbarian", "item": "Buckler"})
        bought = ws.receive_json()
        assert bought["op"] == "ok" and bought["data"]["heroes"]["barbarian"]["evasion"] == 11
        res = c.portal.call(zg.load_quest, store, 99, False)
        assert res["ok"] is False and "not available" in res["message"]
        res = c.portal.call(zg.load_quest, store, 2, False)
        assert res["ok"] and res["name"] == "The Rescue of Sir Ragnar", res
        ws.send_json({"op": "get", "id": 4, "path": "game/state"})
        state = ws.receive_json()["data"]
        assert state["quest"] == 2 and state["board"]["stairs"] == {"x": 10, "y": 7}
        assert state["phase"] == "heroes" and state["heroes"]["barbarian"]["gold"] == 200
        assert state["heroes"]["barbarian"]["evasion"] == 11 and state["heroes"]["barbarian"]["slots"]["offHand"] == "Buckler"
        assert [p for p in store.paths() if p.startswith("zargon/quest")] == ["zargon/quest2"]
        res = c.portal.call(zg.load_quest, store, 1, False)
        assert res["ok"] is False and "in progress" in res["message"]


def test_armory_screen_lists_gdd_cards(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c:
        cards_listed = c.get("/api/armory").json()
    names = {x["name"] for x in cards_listed}
    assert "Caltrops" not in names and "Bandolier" not in names
    assert {"Broadsword", "Greataxe", "Buckler", "Tower Shield", "Crossbow", "Dagger", "Arcane Talisman"} <= names
    assert all(x["year"] == 2021 for x in cards_listed)


def test_restarting_a_quest_reshuffles_the_treasure_deck():
    async def go(tmp: Path):
        store = DocStore(tmp / "s.json")
        await act(store, "new_game", {"quest": 1})
        await store.set("zargon/deck", {"quest": 1, "note": "", "remaining": {"Gold Coins (25)": 1}, "drawn": [
            {"card": "Potion of Healing", "hero": "elf", "round": 2}]})
        assert (await act(store, "new_game", {"quest": 1})).data["round"] == 1
        assert store.get("zargon/deck").data == deckmod.new_deck(1)
        c = camp.new_campaign()
        c["heroes"]["elf"]["backpack"] = ["Potion of Healing"]
        c["heroes"]["elf"]["items"] = ["Potion of Healing"]
        await store.set("campaign", c)
        await act(store, "new_game", {"quest": 1})
        assert store.get("zargon/deck").data == deckmod.new_deck(1, {"Potion of Healing": 1})

    with tempfile.TemporaryDirectory() as d:
        asyncio.run(go(Path(d)))
