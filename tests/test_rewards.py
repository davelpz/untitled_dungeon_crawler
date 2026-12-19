"""Quest rewards and bounties as quest data (issue #39): paid by end_quest from the quest file's ``reward`` and
``bounty`` (hqgm.rules.campaign.quest_rewards), to the heroes still alive."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from hqgm import quests
from hqgm.rules import campaign as camp
from hqgm.rules.effects import damage_monster
from hqgm.rules.intents import new_game
from hqgm.server import create_app

ROOT = Path(__file__).resolve().parent.parent


def quest(n: int) -> dict:
    return json.loads((ROOT / "data" / "quests" / "base" / f"quest{n}.json").read_text(encoding="utf-8"))


def ended(q: dict, outcome: str, dead_heroes=(), **state) -> tuple[dict, dict]:
    """End quest q with these heroes dead and these game/state fields; returns (campaign, summary)."""
    s = new_game(q)
    for h in dead_heroes:
        s["heroes"][h].update(alive=False, body=0)
    s.update(state)
    c = camp.new_campaign()
    return c, camp.end_quest(c, s, q, outcome)


def gold(c: dict) -> dict:
    return {h: c["heroes"][h]["gold"] for h in ("barbarian", "dwarf", "elf", "wizard")}


def test_a_shared_reward_for_winning_is_divided_among_the_survivors():
    """Quest 2: 240 gold divided among the heroes if Sir Ragnar is rescued (the quest won)."""
    c, summary = ended(quest(2), "won")
    assert gold(c) == {"barbarian": 60, "dwarf": 60, "elf": 60, "wizard": 60}
    assert summary["rewards"] == ["Reward (Sir Ragnar reaches the stairway alive): 60 gold to each hero (240 shared)."]
    c, _ = ended(quest(2), "won", dead_heroes=["elf"])
    assert gold(c) == {"barbarian": 80, "dwarf": 80, "elf": 0, "wizard": 80}      # the fallen get no share
    c, summary = ended(quest(2), "abandoned")
    assert gold(c) == {"barbarian": 0, "dwarf": 0, "elf": 0, "wizard": 0}
    assert summary["rewards"] == ["No reward (Sir Ragnar reaches the stairway alive): not earned."]


def test_a_reward_for_a_kill_is_paid_whatever_the_outcome():
    """Quest 3: 180 gold, divided, when Ulag is destroyed, even if the heroes then go home early."""
    c, _ = ended(quest(3), "abandoned", dead=["ulag"])
    assert gold(c) == {"barbarian": 45, "dwarf": 45, "elf": 45, "wizard": 45}
    c, _ = ended(quest(3), "won", dead=["or1"])
    assert gold(c) == {"barbarian": 0, "dwarf": 0, "elf": 0, "wizard": 0}


def test_a_reward_per_hero_and_a_title():
    """Quest 7 (100 gold each on returning) and Quest 14 (surviving heroes are named Champion), on a quest of
    our own. A title is kept in the campaign, shown on the next quest's heroes, and lost with a new character."""
    q = {**quest(1), "reward": [{"gold": 100, "condition": "back at the stairway"}, {"title": "Champion"}]}
    c, summary = ended(q, "won", dead_heroes=["wizard"])
    assert gold(c) == {"barbarian": 100, "dwarf": 100, "elf": 100, "wizard": 0}
    assert c["heroes"]["elf"]["titles"] == ["Champion"] and "titles" not in c["heroes"]["wizard"]
    assert summary["heroes"]["elf"]["titles"] == ["Champion"]
    assert "Every surviving hero is named Champion." in summary["rewards"]
    s = new_game(quest(1))
    camp.apply_to_state(s, quest(1), c)
    assert s["heroes"]["elf"]["titles"] == ["Champion"] and "titles" not in s["heroes"]["wizard"]
    s2 = new_game(q)                                          # winning again does not name them twice
    camp.end_quest(c, s2, q, "won")
    assert c["heroes"]["elf"]["titles"] == ["Champion"]


def test_a_bounty_pays_the_killer_by_monster_type():
    """Quest 11: 10 gold a goblin, 20 an orc, 30 an abomination, 50 a Dread warrior, to whoever kills it."""
    q = {**quest(1), "bounty": {"goblin": 10, "orc": 20, "abomination": 30, "dread_warrior": 50}}
    killed_by = {"g1": "barbarian", "o1": "barbarian", "d1": "elf", "w9": "dwarf", "x1": "wizard"}
    killed_type = {"g1": "goblin", "o1": "orc", "d1": "dread_warrior", "w9": "orc", "x1": "orc"}
    c, summary = ended(q, "failed", dead_heroes=["wizard"], killedBy=killed_by, killedType=killed_type)
    assert gold(c) == {"barbarian": 30, "dwarf": 20, "elf": 50, "wizard": 0}      # a dead killer collects nothing
    assert "Bounty: the Barbarian earns 30 gold for the monsters they destroyed." in summary["rewards"]


def test_a_bounty_in_a_save_from_before_kill_types_uses_the_quest_monsters():
    q = {**quest(1), "bounty": {"orc": 20}}
    orc = next(m["id"] for m in q["monsters"] if m["t"] == "orc")
    c, _ = ended(q, "won", killedBy={orc: "dwarf"})
    assert c["heroes"]["dwarf"]["gold"] == 20


def test_a_kill_records_who_did_it_and_the_monster_type():
    s = new_game(quest(1))
    s["monsters"] = {"g1": {"id": "g1", "t": "goblin", "x": 2, "y": 2, "body": 1, "maxBody": 1, "move": 10,
                            "attack": 2, "defend": 1, "mind": 1}}
    damage_monster(s, "g1", 1, "Ball of Flame", by="wizard")
    assert s["killedBy"] == {"g1": "wizard"} and s["killedType"] == {"g1": "goblin"} and s["dead"] == ["g1"]


def test_zargons_extra_gold_comes_on_top():
    s = new_game(quest(2))
    c = camp.new_campaign()
    summary = camp.end_quest(c, s, quest(2), "won", reward_each=5)
    assert gold(c)["dwarf"] == 65 and summary["rewards"][-1] == "Malakor adds 5 gold to each surviving hero."


def test_the_quest_checker_knows_rewards_and_bounties():
    q = quest(1)
    assert quests.validate({**q, "reward": [{"gold": 100, "split": True, "when": {"killed": ["ga1"]}},
                                            {"title": "Champion"}], "bounty": {"orc": 20}}) == []
    errors = quests.validate({**q, "reward": [{"gold": "lots"}, {"split": True}, {"gold": 5, "when": "later"},
                                              {"gold": 5, "when": {"killed": ["nobody"]}}, {"gold": 5, "paid": 1}],
                              "bounty": {"dragon": 10, "orc": 0}})
    assert len(errors) == 7, errors
    for n in range(1, 6):
        assert quests.validate(quest(n)) == [], n


def test_end_quest_over_the_server_pays_and_logs_the_reward(tmp_path):
    """Quest 3 with Ulag destroyed: each hero's share is in the campaign, in the tool's result and on the board's
    log."""
    from hqgm import gm_tools as zg
    with TestClient(create_app(tmp_path / "session.json")) as c:
        store = c.app.state.store
        assert c.portal.call(zg.load_quest, store, 3, True)["ok"]
        c.portal.call(store.merge, "game/state", {"dead": ["ulag"]})
        res = c.portal.call(zg.end_quest, store, "won", 0, None)
        assert res["ok"] and res["rewards"] == ["Reward (Ulag is destroyed): 45 gold to each hero (180 shared)."], res
        assert store.get("campaign").data["heroes"]["barbarian"]["gold"] == 45
        assert any("45 gold to each hero" in e["m"] for e in store.get("game/state").data["log"])


# ----- the ending scroll -----

def test_the_ending_scroll_has_the_outcome_the_closing_words_rewards_and_the_fallen():
    s = new_game(quest(2))
    s["heroes"]["elf"].update(alive=False, body=0)
    s["heroes"]["wizard"].update(alive=False, body=0)
    c = camp.new_campaign()
    summary = camp.end_quest(c, s, quest(2), "won", give={"elf": "dwarf"})
    n = camp.ending_note(quest(2), "won", summary, "  Sir Ragnar is home.  ", "end2-9", 123)
    assert (n["kind"], n["eyebrow"], n["title"], n["text"]) == \
           ("ending", "Victory!", "Quest 2: The Rescue of Sir Ragnar", "Sir Ragnar is home.")
    assert n["lines"] == ["Reward (Sir Ragnar reaches the stairway alive): 120 gold to each hero (240 shared).",
                          "The Elf fell. The Dwarf carries their things home.",
                          "The Wizard fell, and the monsters claimed everything they carried."]
    n = camp.ending_note(quest(1), "failed", {"heroes": {}}, None, "end1-3", 1)
    assert n["text"] == "None of the heroes came back from this quest." and n["eyebrow"] == "The quest is lost"


def test_end_quest_puts_up_the_ending_scroll_with_nothing_secret(tmp_path):
    from hqgm import gm_tools as zg
    with TestClient(create_app(tmp_path / "session.json")) as c:
        store = c.app.state.store
        res = c.portal.call(zg.end_quest, store, "won", 0, None, "Verag is dust. The catacombs are quiet again.")
        assert res["ok"], res
        note = store.get("game/state").data["note"]
        assert note["kind"] == "ending" and note["text"] == "Verag is dust. The catacombs are quiet again."
        assert note["title"] == "Quest 1: The Trial" and note["ts"] > 0
        # Only these public fields go to the browser: nothing from the quest's notes.
        assert set(note) == {"id", "kind", "outcome", "eyebrow", "title", "text", "lines", "gold", "hero", "ts"}
