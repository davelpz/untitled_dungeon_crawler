"""How a quest ends (issue #38, hqgm.rules.ending): the quest file's ``win``, everyone home on the stairway,
escaping by the stairs, and ``questOver`` telling Claude (through "go") that the quest can be ended."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rigs import FX, QUEST, turn_of

from hqgm import quests
from hqgm.actions import apply_action
from hqgm.rules import Illegal, ending
from hqgm.rules import campaign as camp
from hqgm.rules import zargon as rz
from hqgm.rules.intents import new_game
from hqgm.rules.items import use_item

ROOT = Path(__file__).resolve().parent.parent


def quest(n: int) -> dict:
    return json.loads((ROOT / "data" / "quests" / "base" / f"quest{n}.json").read_text(encoding="utf-8"))


def away(s: dict, hid: str = "barbarian") -> dict:
    s["heroes"][hid].update(x=6, y=15)                 # off the stairway (room O is 1-4, 14-17)
    return s


def test_quest_1_is_won_when_verag_is_dead_and_everyone_is_home():
    s = new_game(QUEST)                                # all four start on the stairway
    assert ending.outcome(s, QUEST) is None            # Verag still lives
    s["dead"] = ["ga1"]
    away(s)
    assert ending.outcome(s, QUEST) is None            # the Barbarian is not home yet
    s["heroes"]["barbarian"].update(x=1, y=14)
    ending.check(s, QUEST)
    assert s["questOver"]["outcome"] == "won"
    assert s["log"][-1]["m"].startswith("The quest is won!") and "Press End the quest" in s["log"][-1]["m"]
    n = len(s["log"])
    ending.check(s, QUEST)
    assert len(s["log"]) == n                          # said once
    away(s)
    ending.check(s, QUEST)
    assert "questOver" not in s                        # someone stepped off again


def test_a_fallen_hero_does_not_have_to_come_home_but_someone_must():
    s = new_game(QUEST)
    s["dead"] = ["ga1"]
    away(s, "elf")["heroes"]["elf"].update(alive=False, body=0)
    assert ending.outcome(s, QUEST)["outcome"] == "won"
    for h in s["heroes"].values():
        h.update(alive=False, body=0)
    assert ending.outcome(s, QUEST) == {"outcome": "failed", "why": "every hero has fallen"}


def test_the_other_kinds_of_goal():
    q2 = quest(2)
    s = new_game(q2)
    assert ending.outcome(s, q2) is None
    st = q2["stairs"]
    s["allies"] = {"ragnar": {"id": "ragnar", "name": "Sir Ragnar", "x": st["x"], "y": st["y"], "alive": True}}
    assert ending.outcome(s, q2)["outcome"] == "won"
    s["allies"]["ragnar"]["alive"] = False
    assert ending.outcome(s, q2) is None

    q4 = quest(4)
    s = new_game(q4)
    for h in ("barbarian", "dwarf"):
        s["heroes"][h]["carrying"] = "Royal Chest"
    assert ending.outcome(s, q4) is None                # two chests of three
    s["heroes"]["elf"]["carrying"] = "Royal Chest"
    assert ending.outcome(s, q4)["outcome"] == "won"

    q5 = quest(5)
    s = new_game(q5)
    assert ending.outcome(s, q5) is None
    s["items"] = {"wizard": ["Talisman of Lore"]}
    assert ending.outcome(s, q5)["outcome"] == "won"


def test_a_quest_without_win_is_left_to_claude_unless_everyone_falls():
    q = {k: v for k, v in QUEST.items() if k != "win"}
    s = new_game(q)
    s["dead"] = ["ga1"]
    assert ending.outcome(s, q) is None


def test_escaping_by_the_stairs(rig):
    """Quests 6, 9 and 10: a hero who steps onto the stairway leaves the board, and counts as a survivor."""
    rig()
    q = {**QUEST, "escape": True, "win": {}}
    s = turn_of("barbarian", moves=3)
    for h in s["heroes"].values():
        h.update(x=5, y=14)                            # everyone just outside room O's stairway... in a row
    s["heroes"]["barbarian"].update(x=3, y=14)
    s["heroes"]["dwarf"].update(x=5, y=15)
    s["heroes"]["elf"].update(x=5, y=16)
    s["heroes"]["wizard"].update(x=6, y=16)
    apply_action(s, q, "step", {"to": [2, 14]}, FX)    # onto the stairway
    b = s["heroes"]["barbarian"]
    assert b["escaped"] and not b["alive"] and s["active"] == "dwarf"
    assert "climbs the stairway and escapes" in " ".join(e["m"] for e in s["log"][-3:])
    assert "questOver" not in s                         # three heroes are still in the dungeon
    for h in ("dwarf", "elf"):
        s["heroes"][h].update(escaped=True, alive=False)
    s["heroes"]["wizard"].update(alive=False, body=0)   # the Wizard fell
    ending.check(s, q)
    assert s["questOver"] == {"outcome": "won", "why": "every surviving hero has escaped"}
    c = camp.new_campaign()
    summary = camp.end_quest(c, s, q, "won")
    assert summary["heroes"]["wizard"].get("died") and not summary["heroes"]["barbarian"].get("died")
    s2 = new_game(QUEST)
    camp.apply_to_state(s2, QUEST, c)
    assert "escaped" not in s2["heroes"]["barbarian"] and s2["heroes"]["barbarian"]["alive"]


def test_escaped_heroes_share_the_reward_and_cannot_be_raised(rig):
    q = {**QUEST, "escape": True, "win": {}, "reward": {"gold": 200, "split": True}}
    s = new_game(q)
    s["heroes"]["barbarian"].update(escaped=True, alive=False)
    s["heroes"]["dwarf"].update(alive=False, body=0)
    c = camp.new_campaign()
    camp.end_quest(c, s, q, "won")
    assert c["heroes"]["barbarian"]["gold"] == 66 and c["heroes"]["dwarf"]["gold"] == 0
    s = turn_of("elf")
    s["heroes"]["barbarian"].update(escaped=True, alive=False)
    s["items"] = {"elf": ["Elixir of Life"]}
    with pytest.raises(Illegal, match="fallen hero"):
        use_item(s, QUEST, "elf", "Elixir of Life", "barbarian", 1, 0)


def test_a_choice_of_ways_to_win():
    """Quest 10: every monster dead, or every hero gone."""
    q = {**QUEST, "escape": True, "win": [{"killed": "all", "home": False}, {}]}
    s = new_game(q)
    away(s)
    s["dead"] = [m["id"] for m in q["monsters"]]
    assert ending.outcome(s, q)["outcome"] == "won"


def test_go_says_end_quest_once_the_quest_can_be_ended():
    s = new_game(QUEST)
    s["dead"] = ["ga1"]
    ending.check(s, QUEST)
    nxt = rz.next_step(s)
    assert nxt["do"] == "end_quest" and nxt["outcome"] == "won"
    s["phase"] = "armory"                              # ended: nothing to do
    assert rz.next_step(s)["do"] == "wait"


def test_the_quest_checker_knows_win_and_escape():
    q = quest(2)
    assert quests.validate({**q, "win": [{"killed": "all", "home": False}, {"allyHome": "ragnar"}], "escape": True}) == []
    errors = quests.validate({**QUEST, "escape": "yes",
                              "win": [{"killed": ["nobody"]}, {"carrying": "chest"}, {"allyHome": "ragnar"},
                                      {"home": "maybe"}, {"soon": True}, "won"]})
    assert len(errors) == 7, errors


def test_carried_win_condition_recognizes_equipped_artifacts_in_active_slots():
    """Issue #2: Quest 5 (Talisman of Lore) and Quest 13 (Spirit Blade) win when the artifact is equipped."""
    q5 = quest(5)
    s5 = new_game(q5)
    s5["heroes"]["wizard"]["slots"]["accessory"] = "Talisman of Lore"
    assert (ending.outcome(s5, q5) or {}).get("outcome") == "won"

    q13 = quest(13)
    s13 = new_game(q13)
    s13["heroes"]["barbarian"]["slots"]["mainHand"] = "Spirit Blade"
    assert (ending.outcome(s13, q13) or {}).get("outcome") == "won"


def test_when_the_first_hero_falls_on_their_own_turn_play_passes_to_the_next():
    """Found with #38: the Barbarian (first in turn order) falling on his own turn passed play straight to Zargon,
    skipping the Dwarf, Elf and Wizard."""
    from hqgm.rules import effects
    from hqgm.rules.turns import end_turn
    s = turn_of("barbarian")
    s["heroes"]["barbarian"]["body"] = 1
    effects.damage_hero(s, "barbarian", 2, "A spear trap")
    end_turn(s)
    assert s["phase"] == "heroes" and s["active"] == "dwarf"
