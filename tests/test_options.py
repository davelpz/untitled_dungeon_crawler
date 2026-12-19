"""What the players may do right now (issue #7, hqgm/rules/options.py): the server works it out from game/state
and the board only draws it. These pin down each part, and that nothing hidden reaches the browser."""

from __future__ import annotations

import inspect
import json

from fastapi.testclient import TestClient
from rigs import QUEST, orc, turn_of

from hqgm.rules import equipment
from hqgm.rules import options as op
from hqgm.server import create_app


def corridor(*monsters: dict, hero: str = "barbarian", moves: int = 3) -> dict:
    """Quest 1, ``hero`` alone in the open corridor at (12, 12) (fog off), the others parked far away."""
    s = turn_of(hero, *monsters, moves=moves)
    for hid, (x, y) in zip(s["order"], [(12, 12), (0, 0), (25, 0), (0, 18)], strict=True):
        s["heroes"][hid].update(x=x, y=y)
    if hero != "barbarian":
        s["heroes"]["barbarian"].update(x=0, y=1)
        s["heroes"][hero].update(x=12, y=12)
    s.pop("seenCells", None)
    return s


def test_options_never_see_the_quest_map():
    """hero_options takes game/state only: it cannot avoid (and so give away) a monster nobody has seen."""
    assert list(inspect.signature(op.hero_options).parameters) == ["state"]


def test_the_browser_gets_options_but_no_hidden_monster(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "sub", "path": "game/state"})
        data = ws.receive_json()["data"]
    assert data["options"]["turn"]["hero"] == "barbarian"
    text = json.dumps(data["options"])
    hidden = [m["id"] for m in QUEST["monsters"] if m["id"] not in data.get("seenM", [])]
    assert hidden and not any(f'"{mid}"' in text for mid in hidden)


def test_move_ends_and_paths():
    s = corridor(moves=3)
    move = op.turn_options(s)["move"]
    assert "15,12" in move["ends"] and "12,15" in move["ends"] and "16,12" not in move["ends"]   # 3 squares
    path, k = [], "15,12"
    while k != "12,12":
        path.insert(0, k)
        k = move["prev"][k]
    assert path == ["13,12", "14,12", "15,12"]


def test_a_move_may_pass_a_hero_but_not_end_on_one_and_stops_at_a_monster():
    s = corridor(orc("or9", 12, 14), moves=3)
    s["heroes"]["dwarf"].update(x=13, y=12)
    move = op.turn_options(s)["move"]
    assert "13,12" not in move["ends"] and "14,12" in move["ends"]   # over the Dwarf, not onto him
    assert "12,14" not in move["ends"] and "12,15" not in move["ends"]  # the orc blocks the way south


def test_fog_keeps_moves_inside_what_the_heroes_have_explored():
    s = corridor(moves=3)
    s["seenCells"] = ["12,12", "13,12"]
    assert op.turn_options(s)["move"]["ends"] == ["13,12"]


def test_attacks_per_weapon():
    s = corridor(orc("or9", 13, 12), orc("or8", 12, 16), moves=0)
    h = s["heroes"]["barbarian"]
    h["slots"]["mainHand"] = "Dagger"
    h["weapon"] = "Dagger"
    equipment.sync_stats("barbarian", h)
    t = op.turn_options(s)
    assert t["near"] == ["or9", "or8"]
    assert t["attacks"]["or9"][0]["weapon"] == "Dagger" and t["attacks"]["or9"][0]["how"] == "melee"
    assert t["attacks"]["or8"][0]["weapon"] == "Dagger" and t["attacks"]["or8"][0]["how"] == "throw"


def test_each_way_to_attack_says_accuracy_and_power(rig):
    from rigs import FX

    from hqgm.rules import combat, effects
    rig(reds=(18, 4, 4, 4, 4, 4))
    s = corridor(orc("or9", 13, 12), moves=0)
    h = s["heroes"]["barbarian"]
    h["slots"]["mainHand"] = "Broadsword"
    equipment.sync_stats("barbarian", h)
    # Barbarian base acc 2 + Broadsword 1 = 3; base pwr 2 + Broadsword 2 = 4
    w = op.turn_options(s)["attacks"]["or9"][0]
    assert w["accuracy"] == 3 and w["power"] == 4
    effects.add(h, "powerBonus", "Potion of Strength", n=2)
    combat.attack(s, "barbarian", "or9", FX, weapon="Broadsword")
    assert len(s["dice"]["d6"]) == 6


def test_crossbow_and_fists_offered_when_adjacent():
    s = corridor(orc("or9", 13, 12), moves=0)
    h = s["heroes"]["barbarian"]
    h["slots"]["mainHand"] = "Crossbow"
    h["weapon"] = "Crossbow"
    equipment.sync_stats("barbarian", h)
    opts = op.turn_options(s)["attacks"]["or9"]
    assert {o["weapon"] for o in opts} == {"Crossbow", "fists"}


def test_jumps_and_disarming_a_found_trap():
    s = corridor(hero="dwarf", moves=4)
    s["traps"] = {"13,12": {"x": 13, "y": 12, "kind": "pit", "sprung": False}}
    t = op.turn_options(s)
    assert {"trap": [13, 12], "to": [14, 12]} in t["jumps"]
    assert t["disarm"] == [{"x": 13, "y": 12, "kind": "pit"}]
    assert "13,12" in t["move"]["ends"] and "14,12" not in t["move"]["ends"]   # onto the trap, never through it
    s2 = corridor(hero="elf", moves=4)
    s2["traps"] = s["traps"]
    assert op.turn_options(s2)["disarm"] == []                                  # no Tool Kit, not the Dwarf


def test_no_jump_over_a_pit_with_a_hero_in_it():
    """Playtest (Quest 5, 8 Dec 2026): the Wizard stood in a sprung pit and the board offered the Barbarian a jump
    the server refused. Falling short would put two heroes in one pit, so the jump is not offered at all."""
    s = corridor(hero="dwarf", moves=4)
    s["traps"] = {"13,12": {"x": 13, "y": 12, "kind": "pit", "sprung": True}}
    s["heroes"]["elf"].update(x=13, y=12)
    assert op.turn_options(s)["jumps"] == []
    s["heroes"]["elf"].update(x=1, y=1)                                          # the pit is empty again
    assert {"trap": [13, 12], "to": [14, 12]} in op.turn_options(s)["jumps"]


def test_escorted_ally_moves_after_the_escort():
    s = corridor(moves=0)
    s["allies"] = {"ragnar": {"id": "ragnar", "name": "Sir Ragnar", "x": 12, "y": 13, "body": 2, "maxBody": 2,
                              "defend": 2, "moveDice": 1, "escort": "barbarian", "alive": True}}
    assert op.turn_options(s)["escort"] == "ragnar" and "ally" not in op.turn_options(s)
    s["turn"].update(allyRoll=2, allyLeft=2)
    t = op.turn_options(s)
    assert t["ally"]["id"] == "ragnar" and "12,15" in t["ally"]["ends"] and "move" not in t
    assert "12,12" not in t["ally"]["ends"]                  # not onto his escort


def test_no_turn_options_outside_a_hero_turn_or_while_a_defense_waits():
    s = corridor()
    s["pending"] = [{"id": "p1", "mid": "or9", "hero": "barbarian", "hits": 1}]
    assert op.turn_options(s) is None
    s = corridor()
    s.update(phase="zargon", active=None)
    assert op.hero_options(s)["turn"] is None


def test_cards_each_hero_holds():
    s = corridor()
    s["heroes"]["wizard"]["cooldowns"] = {"Tempest": 2}
    s["items"] = {"elf": ["Potion of Healing", "Leather Armor", "Rod of Telekinesis", "Mystery Brew"]}
    o = op.hero_options(s)["heroes"]
    book = o["wizard"]["spells"]
    assert len(book) == 9 and {c["school"] for c in book} == {"Fire", "Water", "Air"}
    assert [c["name"] for c in book if c["cooldownLeft"] > 0] == ["Tempest"]
    assert next(c for c in book if c["name"] == "Fireball")["target"] == "monster"
    assert o["barbarian"]["spells"] == []
    assert len(o["barbarian"]["abilities"]) == 2
    items = o["elf"]["items"]
    assert [(i["name"], i["use"], i["equip"]) for i in items] == [
        ("Potion of Healing", True, False),
        ("Leather Armor", False, True),
        ("Rod of Telekinesis", True, False),
        ("Mystery Brew", False, False),
    ]


def test_doors_vines_chests_and_treasure_searches():
    s = turn_of("barbarian", moves=0)
    s["heroes"]["barbarian"].update(x=3, y=17)
    s["heroes"]["dwarf"].update(x=3, y=16)
    s["heroes"]["dwarf"]["effects"] = [{"kind": "restrained", "src": "Creeping Grasp"}]
    s["doors"] = {"H:3:18": "closed"}
    s["furniture"] = {"ch1": {"id": "ch1", "t": "chest", "x": 4, "y": 17, "w": 1, "h": 1, "carry": True}}
    t = op.turn_options(s)
    assert t["doors"] == ["H:3:18"] and t["freeVines"] == ["dwarf"] and t["pickUp"] == ["ch1"]
    assert t["searchTreasure"] is True and t["canCast"] is False


def test_a_hero_whose_equipment_is_taken_is_offered_no_spells_items_or_weapons():
    """Quest 6 (hqgm.rules.equipment): robbed heroes fight bare-handed, cast nothing, use nothing."""
    q = dict(QUEST, equipmentTaken={"attack": 1, "defend": 2})
    s = corridor(orc("or1", 13, 12), hero="wizard")
    equipment.take(s, q)
    s["items"]["wizard"] = ["Potion of Healing"]
    o = op.hero_options(s)
    assert o["heroes"]["wizard"]["taken"] is True and o["heroes"]["wizard"]["items"][0]["use"] is False
    assert o["turn"]["canCast"] is False
    assert o["turn"]["attacks"]["or1"][0]["weapon"] == "fists" and o["turn"]["attacks"]["or1"][0]["how"] == "fists"
    equipment.give_back(s, "wizard")
    o = op.hero_options(s)
    assert o["turn"]["canCast"] is True and o["heroes"]["wizard"]["items"][0]["use"] is True


def test_backpack_gear_is_marked_equippable_for_allowed_heroes():
    """In GDD v1.4, gear in the Backpack is equippable (`equip: True`) only by heroes allowed to use it."""
    s = corridor(orc("or1", 13, 12), hero="wizard")
    s["items"] = {"wizard": ["Potion of Healing", "Wizard’s Cloak", "Ring of Protection"], "elf": ["Wizard’s Cloak"]}
    o = op.hero_options(s)
    assert [i["equip"] for i in o["heroes"]["wizard"]["items"]] == [False, True, True]
    assert o["heroes"]["elf"]["items"][0]["equip"] is False


def test_searches_the_rules_forbid_are_greyed_out_with_the_reason():
    """GDD v1.4 section 11.2: combined traps_and_secrets and party-wide once-per-room treasure search."""
    s = turn_of("dwarf", orc("or1", 3, 18), moves=0)
    s["heroes"]["dwarf"].update(x=3, y=17)
    s["doors"] = {"H:3:18": "open"}
    t = op.turn_options(s)
    assert t["searchWhy"]["treasure"] == "A monster is in sight."
    assert t["searchWhy"]["traps_and_secrets"] == "A monster is in sight."
    assert t["searchTreasure"] is False
    s["monsters"]["or1"].update(x=4, y=14)
    s["searched"] = {}
    t = op.turn_options(s)
    assert t["searchWhy"]["treasure"] == "A monster is in this room." and t["searchTreasure"] is False
    s["monsters"] = {}
    s["searched"] = {"O": ["dwarf"]}
    t = op.turn_options(s)
    assert t["searchWhy"]["treasure"] == "This room has already been searched for treasure."
    assert t["searchWhy"]["traps_and_secrets"] is None
    s["heroes"]["dwarf"].update(x=3, y=18)
    assert op.turn_options(s)["searchWhy"]["treasure"] == "Search for treasure inside a room."


# ----- the options and the intents agree (issue #76) -----
# Both call one refusal function per action, the options with what the heroes know and the intents with the full
# quest map. With nothing hidden (the whole of room O revealed) the two must offer and allow exactly the same.

import copy as _copy  # noqa: E402
import itertools  # noqa: E402

import pytest  # noqa: E402

from hqgm import dice  # noqa: E402
from hqgm.rules import Illegal, intents, traps  # noqa: E402
from hqgm.rules.reveal import reveal_room  # noqa: E402

# Room O of Quest 1 (x 1-4, y 14-17, the stairway at 1-2, 14-15) with a pit, a spear and a falling block.
QT = _copy.deepcopy(QUEST)
QT["traps"] = [{"x": 3, "y": 15, "kind": "pit"}, {"x": 3, "y": 16, "kind": "spear"}, {"x": 4, "y": 16, "kind": "block"}]
TRAPS = {"3,15": "pit", "3,16": "spear", "4,16": "block"}


class _White:
    def choice(self, seq):
        return "white"

    def randint(self, a, b):
        return 6


@pytest.fixture
def white_dice():
    prev = dice.set_rng(_White())
    yield
    dice.set_rng(prev)


def room_o(hero: str, at: tuple[int, int], *, sprung: str | None = None, others: dict | None = None,
           moves: int = 4, restrained: bool = False) -> dict:
    """``hero``'s turn at ``at`` in room O, every trap there found (``sprung``: that one sprung), the room revealed,
    the other heroes at ``others`` or far away."""
    s = turn_of(hero, moves=moves)
    reveal_room(s, QT, "O")
    s.pop("seenCells", None)                     # no fog: the planner may use every square
    for hid, xy in zip([h for h in s["order"] if h != hero], [(10, 1), (12, 1), (14, 1)], strict=True):
        s["heroes"][hid].update(x=xy[0], y=xy[1])
    for hid, xy in (others or {}).items():
        s["heroes"][hid].update(x=xy[0], y=xy[1])
    s["heroes"][hero].update(x=at[0], y=at[1])
    s["traps"] = {k: {"x": int(k.split(",")[0]), "y": int(k.split(",")[1]), "kind": kind, "sprung": k == sprung}
                  for k, kind in TRAPS.items()}
    if restrained:
        s["heroes"][hero]["effects"] = [{"kind": "restrained", "src": "Creeping Grasp"}]
    return s


def allowed(fn) -> bool:
    try:
        fn()
    except Illegal:
        return False
    return True


SCENES = [
    # (hero, where, pit sprung?, other heroes, restrained)
    ("dwarf", (2, 15), None, {}, False),
    ("dwarf", (3, 14), None, {}, False),
    ("dwarf", (4, 15), "3,15", {}, False),
    ("dwarf", (2, 15), "3,15", {"elf": (3, 15)}, False),       # a hero down in the pit
    ("dwarf", (3, 17), None, {"elf": (4, 15)}, False),
    ("dwarf", (2, 16), None, {}, True),                        # held by vines
    ("barbarian", (4, 15), None, {"wizard": (4, 14)}, False),
]


@pytest.mark.parametrize("hero,at,sprung,others,restrained", SCENES)
def test_jumps_offered_are_exactly_the_jumps_allowed(white_dice, hero, at, sprung, others, restrained):
    s = room_o(hero, at, sprung=sprung, others=others, restrained=restrained)
    offered = {(tuple(j["trap"]), tuple(j["to"])) for j in op.turn_options(s)["jumps"]}
    tries = [((tx, ty), (tx + dx, ty + dy)) for k in TRAPS for tx, ty in [map(int, k.split(","))]
             for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    ok = {(t, to) for t, to in tries if allowed(lambda t=t, to=to: traps.jump(_copy.deepcopy(s), QT, list(t), list(to), hero))}
    assert offered == ok


@pytest.mark.parametrize("hero,at,sprung,others,restrained", SCENES)
def test_disarms_offered_are_exactly_the_disarms_allowed(white_dice, hero, at, sprung, others, restrained):
    s = room_o(hero, at, sprung=sprung, others=others, restrained=restrained)
    offered = {(d["x"], d["y"]) for d in op.turn_options(s)["disarm"]}
    ok = {xy for k in TRAPS for xy in [tuple(map(int, k.split(",")))]
          if allowed(lambda xy=xy: traps.disarm(_copy.deepcopy(s), QT, list(xy), hero))}
    assert offered == ok


@pytest.mark.parametrize("hero,at,sprung,others,restrained", SCENES)
def test_first_steps_planned_are_exactly_the_steps_allowed(white_dice, hero, at, sprung, others, restrained):
    """Every square next to the hero the planner would path through is a step the server takes, and back."""
    s = room_o(hero, at, sprung=sprung, others=others, restrained=restrained)
    move = op.turn_options(s)["move"] or {"prev": {}}
    first = {k for k, p in move["prev"].items() if p == f"{at[0]},{at[1]}"}
    ok = {f"{x},{y}" for x, y in ((at[0] + dx, at[1] + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
          if allowed(lambda x=x, y=y: intents.step(_copy.deepcopy(s), QT, [x, y], hero))}
    assert first == ok


def test_doors_offered_are_exactly_the_doors_allowed():
    # Quest 1's doors V:5:2 (squares 4,2 and 5,2) and V:9:2 (8,2 and 9,2); the hero beside one, both or neither.
    for (x, y), door_state in itertools.product([(4, 2), (5, 2), (8, 2), (6, 2), (3, 17)], ["closed", "open"]):
        s = corridor()
        s["heroes"]["barbarian"].update(x=x, y=y)
        s["doors"] = {"V:5:2": door_state, "V:9:2": "closed"}
        offered = set(op.turn_options(s)["doors"])
        ok = {k for k in s["doors"] if allowed(lambda k=k, s=s: intents.open_door(_copy.deepcopy(s), QUEST, k))}
        assert offered == ok, (x, y, door_state)


def test_a_hero_held_by_vines_is_not_offered_a_disarm():
    """Issue #76: the board offered it and the server refused (the drift this module's shared checks end)."""
    s = room_o("dwarf", (2, 15), restrained=True)
    assert op.turn_options(s)["disarm"] == []


def test_the_planner_never_paths_through_a_pit_with_a_hero_in_it():
    """Issue #76: the server refuses that step, so a planned move used to stop halfway."""
    s = room_o("dwarf", (2, 15), sprung="3,15", others={"elf": (3, 15)})
    assert "3,15" not in op.turn_options(s)["move"]["prev"]


def test_quest_10_offers_the_door_to_go_through_and_the_mine_gold():
    """Quest 10 (hqgm.rules.teleport): an open door beside the hero with a step left, and the gold in the mine."""
    import json
    from pathlib import Path

    from hqgm.rules import intents
    from hqgm.rules.intents import new_game
    q10 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest10.json")
                     .read_text(encoding="utf-8"))
    s = new_game(q10)
    s["heroes"]["barbarian"].update(x=4, y=14)
    assert op.turn_options(s)["throughDoor"] is None
    intents.open_door(s, q10, "H:4:14", "barbarian")
    s["turn"].update(moveLeft=2, moveRoll=2)
    t = op.turn_options(s)
    assert t["throughDoor"] == "H:4:14" and t["takeGold"] is False and t["dropGold"] is False
    s["mine"] = {"room": "O", "gold": 5000}
    assert op.turn_options(s)["takeGold"] is True


def test_the_turn_says_who_the_hero_may_hand_things_to():
    """giveTo: every other living hero still on the board, the ones give_item takes (the phone's Give button)."""
    s = turn_of("barbarian")
    s["heroes"]["elf"]["alive"] = False
    s["heroes"]["wizard"]["escaped"] = True
    t = op.turn_options(s)
    assert t is not None and t["giveTo"] == ["dwarf"]
