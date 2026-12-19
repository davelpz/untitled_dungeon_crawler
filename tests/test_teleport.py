"""Quest 10, Castle of Mystery: the teleporting doors (hqgm/rules/teleport.py) and the mine's gold (Dave's rulings,
11 Dec 2026: a Through the door button, only heroes use the doors, a roll of one's own square is rolled again,
and the gold enforced in full)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hqgm.quests import validate
from hqgm.rules import Illegal, combat, events, intents, teleport
from hqgm.rules import options as op
from hqgm.rules.intents import new_game

Q10 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest10.json")
                 .read_text(encoding="utf-8"))
FX = {"id": 1, "ts": 0}


def at_the_stairway_door(moves: int = 3) -> dict:
    """Quest 10 with the Barbarian on square 2/12 by the stairway's door (H:4:14), the door open, moves to spare."""
    s = new_game(Q10)
    s["heroes"]["barbarian"].update(x=4, y=14)
    intents.open_door(s, Q10, "H:4:14", "barbarian")
    s["turn"].update(moveLeft=moves, moveRoll=moves)
    return s


def test_quest_10_is_valid_and_its_doors_lead_into_rock():
    assert validate(Q10) == []
    s = new_game(Q10)
    assert s["board"]["teleport"] is True
    assert "teleport" not in json.dumps(s["board"]).replace('"teleport": true', "")   # the squares stay private
    assert len(Q10["doors"]) == 10 and len(Q10["monsters"]) == 20
    assert Q10["wandering"] is None and "Ollar's ghost" in Q10["wanderingText"]


def test_a_hero_needs_an_open_door_beside_them_and_a_step_of_movement(rig):
    s = new_game(Q10)
    s["heroes"]["barbarian"].update(x=4, y=14)
    s["turn"].update(moveLeft=3, moveRoll=3)
    assert teleport.through_door_refusal(s, "barbarian")[0] is None           # the door is still shut
    intents.open_door(s, Q10, "H:4:14", "barbarian")
    assert teleport.through_door_refusal(s, "barbarian") == ("H:4:14", None)
    s["turn"]["moveLeft"] = 0
    assert "roll to move" in str(teleport.through_door_refusal(s, "barbarian")[1])
    with pytest.raises(Illegal):
        teleport.through_door(s, Q10, "barbarian")


def test_going_through_rolls_two_red_dice_to_a_numbered_square_and_ends_the_move(rig):
    s = at_the_stairway_door()
    rig(reds=(3, 4))                                                          # 7: beside the central room's door
    out = teleport.through_door(s, Q10, "barbarian")
    h = s["heroes"]["barbarian"]
    assert (h["x"], h["y"]) == (15, 9) and out["rolls"][0]["roll"] == 7
    assert s["turn"]["moveLeft"] == 0 and s["turn"]["teleported"] is True
    with pytest.raises(Illegal):
        intents.undo_move(s)                                                  # no taking a teleport back
    assert {"go1", "go2", "go3", "go4"} <= set(s["monsters"])                 # the room is revealed
    assert s["dice"] == {"label": "Barbarian teleports", "red": [3, 4]}
    s["turn"].update(moveLeft=2)
    intents.open_door(s, Q10, "V:16:9", "barbarian")
    assert "one door per turn" in str(teleport.through_door_refusal(s, "barbarian")[1])


def test_a_roll_of_the_square_beside_the_hero_is_rolled_again(rig):
    s = at_the_stairway_door()
    rig(reds=(1, 1, 2, 2))                                                    # 2: where they stand; then 4
    teleport.through_door(s, Q10, "barbarian")
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (4, 6)


def test_landing_on_a_monster_costs_it_1_body_and_teleports_it(rig):
    s = at_the_stairway_door()
    s["monsters"]["zz"] = {"id": "zz", "t": "zombie", "x": 15, "y": 9, "body": 3, "maxBody": 3, "attack": 2,
                           "defend": 3, "move": 5, "mind": 0}
    rig(reds=(3, 4, 4, 4))                                                    # hero 7 onto the zombie; zombie 8
    out = teleport.through_door(s, Q10, "barbarian")
    z = s["monsters"]["zz"]
    assert z["body"] == 2 and (z["x"], z["y"]) == (16, 2)
    assert (s["heroes"]["barbarian"]["x"], s["heroes"]["barbarian"]["y"]) == (15, 9)   # the first hero stays
    assert [r["kind"] for r in out["rolls"]] == ["h", "m"]


def test_a_monster_with_1_body_landed_on_is_destroyed(rig):
    s = at_the_stairway_door()
    rig(reds=(3, 4))
    s["monsters"]["go9"] = {"id": "go9", "t": "goblin", "x": 15, "y": 9, "body": 1, "maxBody": 1, "attack": 2,
                            "defend": 1, "move": 10, "mind": 1}
    teleport.through_door(s, Q10, "barbarian")
    assert "go9" not in s["monsters"] and "go9" in s["dead"]


def test_landing_on_a_hero_hurts_them_and_sends_them_on(rig):
    s = at_the_stairway_door()
    s["heroes"]["dwarf"].update(x=15, y=9)
    hp = s["heroes"]["dwarf"]["hp"]
    rig(reds=(3, 4, 5, 5))                                                    # Barbarian 7 onto the Dwarf; Dwarf 10
    teleport.through_door(s, Q10, "barbarian")
    d = s["heroes"]["dwarf"]
    assert d["hp"] == hp - 1 and (d["x"], d["y"]) == (22, 13)


def test_the_mine_room_offers_its_gold_which_forbids_attacking_and_defending(rig):
    s = new_game(Q10)
    h = s["heroes"]["barbarian"]
    h.update(x=15, y=3)                                                       # in the mine's room
    events.check(s, Q10, FX, 1, 0)
    assert s["mine"] == {"room": "F", "gold": 5000, "x": 14, "y": 4}            # where the map draws the entrance
    t = op.turn_options(s)
    assert t["takeGold"] is True and t["dropGold"] is False
    intents.take_gold(s, "barbarian")
    assert h["mineGold"] == 5000 and op.turn_options(s)["dropGold"] is True
    s["monsters"]["zz"] = {"id": "zz", "t": "zombie", "x": 15, "y": 4, "hp": 8, "maxHp": 8, "movement": 4,
                           "accuracy": 1, "power": 2, "evasion": 9, "armor": 1}
    assert op.turn_options(s)["attacks"] == {}
    with pytest.raises(Illegal, match="may not attack"):
        combat.attack(s, "barbarian", "zz", FX)
    # Carrying the gold drops Evasion to 1 and Armor to 0 (defenseless):
    rig(reds=(2, 3, 4))
    before = h["hp"]
    res, _, _ = combat.resolve_monster_attack(s, "zz", "barbarian")
    assert res["hit"] is True and res["evasion"] == 1 and res["armor"] == 0 and h["hp"] == before - 7
    intents.drop_gold(s, "barbarian")
    assert "mineGold" not in h


def test_a_hero_who_acted_first_can_finish_the_move_through_the_door(rig):
    """Dave, 11 Dec 2026: Karl searched, rolled 9 and walked to the door; his move ended there and the door was
    gone. Since 12 Dec 2026 a hero who acted first keeps the rest of the roll, so the door is still on offer."""
    s = new_game(Q10)
    s["heroes"]["barbarian"].update(x=4, y=14)
    intents.open_door(s, Q10, "H:4:14", "barbarian")
    s["heroes"]["barbarian"].update(x=4, y=15)                                # a step back from it
    s["turn"].update(moveLeft=9, moveRoll=9, actionDone=True)
    intents.step(s, Q10, [4, 14], "barbarian", last=True)
    assert s["turn"]["moveLeft"] == 8                                         # the rest of the roll is kept
    assert teleport.through_door_refusal(s, "barbarian") == ("H:4:14", None)
    assert op.turn_options(s)["throughDoor"] == "H:4:14"                     # the board shows the button
    rig(reds=(3, 4))
    teleport.through_door(s, Q10, "barbarian")
    assert "doorStep" not in s["turn"] and s["turn"]["teleported"] is True


def test_a_hero_who_acted_first_and_used_every_square_gets_no_door(rig):
    s = new_game(Q10)
    s["heroes"]["barbarian"].update(x=4, y=14)
    intents.open_door(s, Q10, "H:4:14", "barbarian")
    s["heroes"]["barbarian"].update(x=4, y=15)                                # a step back from it
    s["turn"].update(moveLeft=1, moveRoll=1, actionDone=True)
    intents.step(s, Q10, [4, 14], "barbarian", last=True)
    assert teleport.through_door_refusal(s, "barbarian")[0] is None


def test_the_quest_is_not_won_while_the_heroes_stand_on_the_stairway_at_the_start():
    """Dave, 11 Dec 2026: "The quest is won!" was logged on the first turn: the heroes start on the stairway, so
    an empty condition (every hero home) held at once. Quest 10 is won by escaping, not by standing there."""
    from hqgm.rules import ending
    s = new_game(Q10)
    assert ending.outcome(s, Q10) is None
    for hid in list(s["heroes"])[:-1]:
        ending.escape(s, hid)
    assert ending.outcome(s, Q10) is None                                     # one hero is still on the board
    ending.escape(s, list(s["heroes"])[-1])
    assert ending.outcome(s, Q10)["outcome"] == "won"


def test_the_defend_button_names_no_dice_for_a_hero_carrying_the_gold():
    """Defense is passive (GDD v1.4): carrying mine gold leaves defendDice empty / 0."""
    s = new_game(Q10)
    s["heroes"]["barbarian"]["mineGold"] = 5000
    assert op.hero_options(s).get("defendDice", {}) == {}


def test_an_escaped_hero_is_not_fallen_and_cannot_be_healed_back():
    """Dave, 11 Dec 2026: the Elf climbed the stairway; Claude's situation called her fallen, Claude gave her a
    Potion of Healing, she "rose" (alive and escaped at once) and vanished from the board."""
    from hqgm.rules import effects, ending, items, zargon
    s = new_game(Q10)
    s["items"] = {"elf": ["Potion of Healing"]}
    s["heroes"]["elf"]["body"] = 5
    ending.escape(s, "elf")
    sit = zargon.situation(s, Q10)
    elf = next(h for h in sit["heroes"] if h["id"] == "elf")
    assert elf["escaped"] is True
    line = next(ln for ln in sit["summary"].splitlines() if "Elf" in ln or "EJ" in ln)
    assert "escaped" in line and "(fallen)" not in line
    with pytest.raises(Illegal, match="escaped"):
        items.use_item(s, Q10, "elf", "Potion of Healing", None, 1, 0)
    assert effects.heal_hero(s, "elf", 3, "Test") == 0
    assert s["heroes"]["elf"]["alive"] is False and s["heroes"]["elf"]["escaped"] is True
    assert op.hero_options(s)["heroes"]["elf"]["items"][0]["use"] is False


def test_a_hero_saved_earlier_is_not_offered_a_death_save_after_escaping():
    """Dave, 11 Dec 2026: the Elf fell, was saved (her name stayed on ``dying``), then escaped: the board offered
    her death save again and she drank her potion."""
    from hqgm.rules import effects, ending
    s = new_game(Q10)
    s["items"] = {"elf": ["Potion of Healing"]}
    s["dying"] = ["elf"]                                                      # left over from the earlier fall
    ending.escape(s, "elf")
    assert effects.dying(s) == [] and "elf" not in s["dying"]
    assert op.hero_options(s)["dying"] == []
    s["dying"] = ["elf"]                                                      # an old save, escaped already
    assert effects.dying(s) == []
