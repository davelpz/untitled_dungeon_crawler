"""Hero actions (hqgm.rules.intents, GDD v1.4): new game, fixed movement, 2 Actions, doors, requests, undo."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from hqgm import roster
from hqgm.rules import Illegal, combat
from hqgm.rules.figures import blocker_at as hidden_blocker
from hqgm.rules.intents import adjust_hp, hero_end_turn, new_game, open_door, request, start_move, step, undo_move

QUEST = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
FX = {"id": "s1", "ts": 0}


def game(moves: int = 0, at: tuple[int, int] | None = None) -> dict:
    s = new_game(QUEST)
    if moves:
        s["turn"].update(moveLeft=moves, actionsLeft=1)
    if at:
        s["heroes"]["barbarian"].update(x=at[0], y=at[1])
    return s


def test_new_game_starts_with_gdd_stats_and_two_actions():
    s = new_game(QUEST, prev_rev=12)
    st = QUEST["stairs"]
    assert [(h["x"], h["y"]) for h in s["heroes"].values()] == [
        (st["x"], st["y"]), (st["x"] + 1, st["y"]), (st["x"], st["y"] + 1), (st["x"] + 1, st["y"] + 1)]
    assert s["heroes"]["wizard"]["hp"] == roster.hero("wizard")["hp"] == s["heroes"]["wizard"]["maxHp"]
    assert s["rev"] == 12 and s["round"] == 1 and s["turn"]["hero"] == "barbarian"
    assert s["turn"]["actionsLeft"] == 2
    assert s["rooms"] == {"O": True} and s["notesTaken"] == []
    assert s["log"][0]["m"].startswith("Quest 1: The Trial.")
    assert "heroStats" not in s["board"] and "doors" not in s["board"]


def test_step_auto_starts_fixed_move_and_reveals():
    s = game(at=(3, 17))
    s["doors"]["H:3:18"] = "open"
    step(s, QUEST, (3, 18))
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (3, 18)
    assert s["turn"]["actionsLeft"] == 1 and s["turn"]["moveLeft"] == 5 and s["turn"]["moved"]
    assert "H:7:18" in s["doors"]


@pytest.mark.parametrize("to, why", [
    ((3, 18), "closed door"),
    ((5, 17), "wall"),
    ((3, 16), "diagonal"),
])
def test_step_refuses_walls_doors_and_diagonals(to, why):
    s = game(moves=3, at=(4, 17))
    if to == (3, 18):
        s["heroes"]["barbarian"].update(x=3, y=17)
    before = copy.deepcopy(s)
    with pytest.raises(Illegal):
        step(s, QUEST, to)
    assert s["heroes"] == before["heroes"], why


def test_step_with_no_actions_or_out_of_turn_is_refused():
    s0 = game()
    s0["turn"]["actionsLeft"] = 0
    with pytest.raises(Illegal, match="No movement or Actions left"):
        step(s0, QUEST, (2, 14))
    s = game(moves=2)
    s["phase"] = "zargon"
    with pytest.raises(Illegal, match="not a hero's turn"):
        step(s, QUEST, (2, 14))


def test_hidden_monster_and_blocked_square_still_stop_a_hero():
    s = game()
    sk = next(m for m in QUEST["monsters"] if m["id"] == "sk1")
    assert hidden_blocker(s, QUEST, sk["x"], sk["y"]) == "a monster"
    b = QUEST["blocked"][0]
    assert hidden_blocker(s, QUEST, b["x"], b["y"]) == "a blocked square"
    rock = QUEST["rock"][0].split(",")
    assert hidden_blocker(s, QUEST, int(rock[0]), int(rock[1])) == "solid rock"
    s["seenM"].append("sk1")
    assert hidden_blocker(s, QUEST, sk["x"], sk["y"]) is None


def test_open_door_needs_the_hero_next_to_a_known_door():
    s = game(at=(2, 15))
    with pytest.raises(Illegal, match="Stand next to the door"):
        open_door(s, QUEST, "H:3:18")
    with pytest.raises(Illegal, match="No known door"):
        open_door(s, QUEST, "H:7:18")
    with pytest.raises(Illegal, match="no door"):
        open_door(s, QUEST, "V:1:1")
    s["heroes"]["barbarian"].update(x=3, y=17)
    open_door(s, QUEST, "H:3:18")
    assert s["doors"]["H:3:18"] == "open" and s["log"][-1]["m"] == "Barbarian opens a door."
    with pytest.raises(Illegal, match="already open"):
        open_door(s, QUEST, "H:3:18")


def test_zargon_can_open_any_door_without_turn_checks():
    s = game()
    s["phase"], s["active"] = "zargon", None
    d = QUEST["doors"][0]
    open_door(s, QUEST, d["key"], check_turn=False)
    assert s["doors"][d["key"]] == "open"


def with_monster(s: dict, x: int, y: int) -> dict:
    s["monsters"]["sk1"] = {"id": "sk1", "t": "skeleton", "x": x, "y": y, "name": None,
                            "hp": 6, "maxHp": 6, "movement": 5, "accuracy": 1, "power": 2, "evasion": 10, "armor": 1}
    return s


def test_attack_needs_an_adjacent_monster_without_a_wall_between():
    s = with_monster(game(at=(3, 17)), 3, 18)
    with pytest.raises(Illegal, match="move adjacent"):
        combat.attack(s, "barbarian", "sk1", FX)
    with pytest.raises(Illegal, match="no such monster"):
        combat.attack(s, "barbarian", "go9", FX)


def test_request_rules():
    s = game(at=(0, 18))
    with pytest.raises(Illegal, match="inside a room"):
        request(s, "treasure", quest=QUEST)
    with pytest.raises(Illegal, match="casts no spells"):
        request(s, "spell", quest=QUEST)
    with pytest.raises(Illegal, match="Unknown request"):
        request(s, "dance", quest=QUEST)
    request(s, "other", quest=QUEST)
    assert s["turn"]["actionsLeft"] == 2
    request(s, "traps_and_secrets", quest=QUEST)
    assert s["turn"]["actionsLeft"] == 1
    request(s, "traps_and_secrets", quest=QUEST)
    assert s["turn"]["actionsLeft"] == 0 and s["turn"]["actionDone"]
    with pytest.raises(Illegal, match="no Actions left"):
        request(s, "traps_and_secrets", quest=QUEST)


def test_a_move_cannot_end_on_another_hero_but_may_pass_over_one():
    s = game(moves=4, at=(3, 15))
    s["heroes"]["dwarf"].update(x=3, y=16)
    with pytest.raises(Illegal, match="end on another hero"):
        step(s, QUEST, (3, 16), last=True)
    step(s, QUEST, (3, 16))
    step(s, QUEST, (3, 17), last=True)


def test_start_move_undo_adjust_hp_and_end_turn():
    s = game(at=(3, 15))
    s["turn"]["sx"], s["turn"]["sy"] = 3, 15
    start_move(s)
    assert s["turn"]["actionsLeft"] == 1 and s["turn"]["moveLeft"] == 6
    step(s, QUEST, (3, 16))
    undo_move(s)
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (3, 15)
    assert s["turn"]["actionsLeft"] == 2 and s["turn"]["moveLeft"] == 0 and not s["turn"]["movedThisTurn"]
    adjust_hp(s, "barbarian", -1)
    assert s["heroes"]["barbarian"]["hp"] == 13
    adjust_hp(s, "barbarian", 1)
    assert s["heroes"]["barbarian"]["hp"] == 14
    hero_end_turn(s)
    assert s["active"] == "dwarf" and s["turn"]["actionsLeft"] == 2


def test_undo_move_works_on_second_action_double_move_and_after_search():
    # Double-Move (Action 1 Move, Action 2 Move -> actionsLeft == 0, actionDone == True):
    s = game(at=(3, 15))
    start_move(s)
    step(s, QUEST, (3, 16))
    step(s, QUEST, (3, 17), last=True)
    # Start 2nd Move action (drains actionsLeft to 0 -> actionDone=True)
    start_move(s)
    assert s["turn"]["actionsLeft"] == 0 and s["turn"]["actionDone"] is True
    step(s, QUEST, (2, 17), last=True)
    undo_move(s)
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (3, 17)
    assert s["turn"]["actionsLeft"] == 1 and s["turn"]["actionDone"] is False
    assert s["turn"]["moved"] is False and s["turn"]["movedThisTurn"] is True

    # Non-Move Action 1 (Search) then Move Action 2:
    s2 = game(at=(3, 15))
    request(s2, "traps_and_secrets", quest=QUEST)
    assert s2["turn"]["actionsLeft"] == 1
    start_move(s2)
    assert s2["turn"]["actionsLeft"] == 0 and s2["turn"]["actionDone"] is True
    step(s2, QUEST, (3, 16), last=True)
    undo_move(s2)
    assert (s2["heroes"]["barbarian"]["x"], s2["heroes"]["barbarian"]["y"]) == (3, 15)
    assert s2["turn"]["actionsLeft"] == 1 and s2["turn"]["actionDone"] is False
    assert s2["turn"]["movedThisTurn"] is False


def test_non_move_action_commits_previous_move_and_blocks_undo():
    s = game(at=(3, 15))
    start_move(s)
    step(s, QUEST, (3, 16), last=True)
    assert s["turn"]["moved"] is True
    request(s, "traps_and_secrets", quest=QUEST)
    assert s["turn"]["moved"] is False
    with pytest.raises(Illegal, match="Nothing to take back"):
        undo_move(s)


def test_undo_move_restores_swift_wind_and_handles_nimble_step():
    from hqgm.rules import effects as fx_

    # Swift Wind buff consumed by start_move is restored when move is taken back:
    s = game(at=(3, 15))
    fx_.add(s["heroes"]["barbarian"], "moveMult", "Swift Wind", mult=2)
    steps = start_move(s)
    assert steps == 12
    assert not fx_.has(s["heroes"]["barbarian"], "moveMult")
    step(s, QUEST, (3, 16), last=True)
    undo_move(s)
    assert fx_.has(s["heroes"]["barbarian"], "moveMult")
    assert s["turn"]["actionsLeft"] == 2

    # Nimble Step freeSteps can be taken back without modifying actionsLeft:
    s2 = game(at=(3, 15))
    s2["turn"]["actionsLeft"] = 0
    s2["turn"]["actionDone"] = True
    s2["turn"]["freeSteps"] = 2
    step(s2, QUEST, (3, 16))
    step(s2, QUEST, (3, 17), last=True)
    assert s2["turn"]["freeSteps"] == 0
    undo_move(s2)
    assert (s2["heroes"]["barbarian"]["x"], s2["heroes"]["barbarian"]["y"]) == (3, 15)
    assert s2["turn"]["freeSteps"] == 2
    assert s2["turn"]["actionsLeft"] == 0
