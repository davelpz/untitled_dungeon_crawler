"""Zargon plays by himself (issue #105, step 1): the built-in tactics (hqgm.rules.tactics), and the listener that
starts his turn when it is due (hqgm.auto_zargon)."""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path

import pytest
from rigs import FX, QUEST, ROOT, orc, turn_of, zturn

from hqgm import actions, auto_zargon, dice, gm_tools
from hqgm.auto_zargon import AutoZargon
from hqgm.changes import start_quest
from hqgm.rules import Illegal, tactics
from hqgm.rules.after_change import after_change
from hqgm.rules.intents import new_game
from hqgm.rules.reveal import reveal_all
from hqgm.rules.zargon import next_step, plays_alone
from hqgm.server import create_app, with_options
from hqgm.store import DocStore

# Room O (the stairway): barbarian 1,14  dwarf 2,14  elf 1,15  wizard 2,15. The corridor south of it is open floor.


def quest(n: int) -> dict:
    return json.loads((ROOT / "data" / "quests" / "base" / f"quest{n}.json").read_text(encoding="utf-8"))


def put(s: dict, **where) -> dict:
    """Stand heroes on squares; a hero left out is fallen, so only the named ones count."""
    for hid, h in s["heroes"].items():
        if hid in where:
            h["x"], h["y"] = where[hid]
        else:
            h.update(alive=False, hp=0)
    s.pop("seenCells", None)              # no fog, unless a test puts it back
    return s


# ----- whom to attack -----

def test_the_weakest_hero_in_reach_is_attacked_unless_zargon_has_a_grudge():
    s = put(zturn(orc("or1", 0, 5)), barbarian=(0, 8), wizard=(0, 2))
    assert s["heroes"]["wizard"]["hp"] < s["heroes"]["barbarian"]["hp"]
    assert tactics.decide(s, QUEST, "or1") == {"monster": "or1", "to": [0, 3], "attack": "wizard"}
    assert tactics.decide(s, QUEST, "or1", favour="barbarian") == {"monster": "or1", "to": [0, 7], "attack": "barbarian"}


def test_a_grudge_out_of_reach_does_not_stop_an_attack():
    s = put(zturn(orc("or1", 0, 5, move=2)), barbarian=(0, 16), wizard=(0, 2))
    assert tactics.decide(s, QUEST, "or1", favour="barbarian")["attack"] == "wizard"


def test_a_stone_hero_is_left_alone():
    s = put(zturn(orc("or1", 0, 5)), barbarian=(0, 8), wizard=(0, 2))
    s["heroes"]["wizard"]["effects"] = [{"kind": "stone", "src": "Flask", "turns": 3}]
    assert tactics.decide(s, QUEST, "or1")["attack"] == "barbarian"
    s["heroes"]["barbarian"]["alive"] = False
    assert tactics.decide(s, QUEST, "or1") is None          # nobody left to harm: it does not even walk


# ----- walking -----

def test_with_nobody_in_reach_a_monster_walks_towards_the_heroes():
    # GDD v1.4: 2 Actions -> double-Move (2 * 4 = 8 squares) when nobody is in attack reach!
    s = put(zturn(orc("or1", 0, 2, move=4)), barbarian=(0, 14))
    assert tactics.decide(s, QUEST, "or1") == {"monster": "or1", "to": [0, 10]}


def test_a_monster_walks_towards_the_grudge_not_the_nearest_hero():
    # Double-Move (2 * 2 = 4 squares) toward target:
    s = put(zturn(orc("or1", 0, 9, move=2)), barbarian=(0, 18), wizard=(0, 3))
    assert tactics.decide(s, QUEST, "or1")["to"] == [0, 5]
    assert tactics.decide(s, QUEST, "or1", favour="barbarian")["to"] == [0, 13]


def test_a_monster_never_stops_where_the_heroes_have_not_explored():
    s = put(zturn(orc("or1", 0, 2, move=4)), barbarian=(0, 14))
    s["seenCells"] = ["0,2", "0,3", "0,4", "0,14"]
    assert tactics.decide(s, QUEST, "or1")["to"] == [0, 4]


def test_a_monster_behind_a_closed_door_stays():
    s = turn_of("barbarian", orc("or1", 11, 9))             # the middle room, its doors closed
    s.update(phase="zargon", active=None, turn=None, zargonDone=False, doors={})
    s.pop("seenCells", None)
    assert tactics.decide(s, QUEST, "or1") is None


def test_the_monsters_behind_follow_the_ones_in_front(rig):
    rig(faces=("white",))
    s = put(zturn(orc("or1", 0, 4), orc("or2", 0, 5)), barbarian=(0, 10))
    out = tactics.play_turn(s, QUEST, FX)
    assert [r["monster"] for r in out["results"]] == ["or2", "or1"]
    assert (s["monsters"]["or2"]["x"], s["monsters"]["or2"]["y"]) == (0, 9)


# ----- a whole turn -----

def test_a_turn_attacks_and_resolves_immediately(rig):
    rig(reds=(15, 4, 4))
    s = zturn(orc("or1", 3, 15, move=0))
    s["heroes"]["wizard"].update(x=3, y=16)
    before = s["heroes"]["wizard"]["hp"]
    out = tactics.play_turn(s, QUEST, FX)
    assert out["results"][0]["attack"] == "wizard" and out["results"][0]["hit"] is True
    assert s["heroes"]["wizard"]["hp"] < before and s["round"] == 2 and s["phase"] == "heroes" and not s.get("pending")


def test_sleeping_skipping_and_stone_monsters_do_nothing(rig):
    rig(reds=(1,))                                           # no 6: the sleeper sleeps on
    s = put(zturn(orc("or1", 0, 7, effects=[{"kind": "sleep", "src": "Sleep"}]), orc("or2", 0, 6, skipRound=1),
                  orc("or3", 0, 5, statue="asleep")), barbarian=(0, 8))
    assert tactics.play_turn(s, QUEST, FX)["results"] == []


def test_only_on_zargons_turn():
    with pytest.raises(Illegal, match="not Malakor's turn"):
        tactics.play_turn(turn_of("elf", orc("or1", 0, 5)), QUEST, FX)


# ----- Dread spells -----

def balur(x: int, y: int, **kw) -> dict:
    from hqgm import roster
    spec = next(dict(m) for m in quest(8)["monsters"] if m["id"] == "balur")
    base = roster.new_monster(spec["t"], "balur", x, y, name=spec.get("name"))
    base.update({k: v for k, v in spec.items() if k not in ("x", "y")})
    if "body" in kw:
        kw = {**kw, "hp": kw["body"]}
    return {**base, **kw}


def test_a_spellcaster_casts_its_list_in_order_and_not_twice(rig):
    rig(reds=(15, 3, 3, 3))
    q = quest(8)
    s = put(zturn(balur(0, 2)), barbarian=(0, 8))
    cast = []
    for _ in range(4):
        s.update(phase="zargon", zargonDone=False)
        out = tactics.play_turn(s, q, FX)
        cast += [r["cast"]["spell"] for r in out["results"] if r["monster"] == "balur" and "cast" in r]
        s["monsters"] = {"balur": s["monsters"]["balur"]}    # without the orcs he summons
        s["pending"] = []
    # In the quest's order, but Firestorm is not for corridors and Escape is kept for fleeing.
    assert cast == ["Ball of Flame", "Tempest", "Summon Orcs", "Fear"]


def test_a_wounded_spellcaster_escapes_and_the_quest_map_gets_it_back():
    q = quest(8)
    s = put(zturn(balur(0, 2, hp=2)), barbarian=(0, 8))
    out = tactics.play_turn(s, q, FX)
    assert "balur" not in s["monsters"]
    back = next(m for m in out["questMonsters"] if m["id"] == "balur")
    assert [back["x"], back["y"]] == q["escapeTo"] and back["hp"] == 2
    assert [e["fx"] for e in s["fx"]["ev"]] == ["escape"]                   # the board's smoke (issue #146)


def test_a_cornered_spellcaster_escapes_before_it_is_hurt():
    s = put(zturn(balur(0, 2)), barbarian=(0, 3))
    assert "questMonsters" in tactics.play_turn(s, quest(8), FX)


def test_a_spellcaster_with_nobody_in_sight_waits():
    s = turn_of("barbarian", balur(11, 9))
    s.update(phase="zargon", active=None, turn=None, zargonDone=False, doors={})
    assert tactics.decide(s, quest(8), "balur") is None


def test_firestorm_only_when_it_burns_more_heroes_than_friends():
    s = zturn(balur(3, 15, spells={"Firestorm": 1}), orc("or1", 3, 14))
    everybody = {"monster": "balur", "cast": {"spell": "Firestorm"}}
    assert tactics.decide(s, quest(8), "balur") == everybody       # four heroes against one orc
    for hid in ("barbarian", "dwarf", "elf"):
        s["heroes"][hid]["alive"] = False
    assert "cast" not in (tactics.decide(s, quest(8), "balur") or {})


# ----- never an illegal move -----

@pytest.mark.parametrize("n", range(1, 15))
def test_every_quest_can_be_played_without_an_illegal_move(n):
    """The whole map revealed, the heroes dropped in at random squares, twenty turns in a row: TurnInPlay refuses
    anything illegal, so a turn that plays to its end made legal moves only."""
    did = {"attack": 0, "steps": 0}
    rng = random.Random(n)
    previous = dice.set_rng(rng)
    q = quest(n)
    try:
        s = new_game(q)
        reveal_all(s, q, open_doors=True)
        for m in s["monsters"].values():
            if m.get("statue"):
                m["statue"] = "awake"
        free = [tuple(map(int, k.split(","))) for m in list(s["monsters"])
                for k in tactics.monster_reach(s, q, m)]
        for _ in range(20):
            if not s["monsters"]:
                break
            taken = {(m["x"], m["y"]) for m in s["monsters"].values()}
            spots = rng.sample(sorted(set(free) - taken), len(s["heroes"]))
            for h, (x, y) in zip(s["heroes"].values(), spots, strict=True):
                h.update(x=x, y=y, alive=True, hp=rng.randint(1, h["maxHp"]), effects=[])
            s.update(phase="zargon", active=None, turn=None, zargonDone=False, pending=[], requests=[], dying=[])
            out = tactics.play_turn(s, q, FX, favour=rng.choice([None, *s["heroes"]]))
            q["monsters"] = out.get("questMonsters", q["monsters"])
            for key in did:
                did[key] += sum(1 for r in out["results"] if r.get(key))
            assert len({(m["x"], m["y"]) for m in s["monsters"].values()}) == len(s["monsters"])
    finally:
        dice.set_rng(previous)
    assert did["attack"] > 5 and did["steps"] > 5, did       # they really fought


# ----- when it plays -----

def test_next_step_tells_claude_to_wait_while_the_server_plays():
    s = zturn(orc("or1", 0, 5))
    assert next_step(s)["do"] == "zargon_turn" and not plays_alone(s)
    s["autoZargon"] = True
    assert next_step(s)["do"] == "wait" and plays_alone(s)
    assert with_options(s)["options"]["zargonPlays"] is True
    # A ruling, a defense still to roll and a finished quest go first, as always.
    s["requests"] = [{"hero": "elf", "kind": "ruling", "round": 1, "x": 1, "y": 15}]
    assert next_step(s)["do"] == "resolve" and not plays_alone(s)
    assert with_options(s)["options"]["zargonPlays"] is False


def test_the_setting_is_a_yes_or_a_no():
    s = new_game(QUEST)
    actions.apply_action(s, QUEST, "auto_zargon", {"on": True}, FX)
    assert s["autoZargon"] is True
    actions.apply_action(s, QUEST, "auto_zargon", {"on": False}, FX)
    assert s["autoZargon"] is False
    with pytest.raises(Illegal, match='"on": true or false'):
        actions.apply_action(s, QUEST, "auto_zargon", {"on": "yes"}, FX)


async def table(tmp_path: Path, *monsters: dict, on: bool = True) -> tuple[DocStore, AutoZargon]:
    """A store at the last hero's turn, with the listener on it and no pause before Zargon plays."""
    store = DocStore(tmp_path / "session.json")
    await start_quest(store, 1, "server")
    s = turn_of("wizard", *monsters)
    s.update(autoZargon=on, rev=store.get("game/state").data["rev"])
    await store.set("game/state", s)
    auto = AutoZargon(store, pause=0)
    store.add_listener(auto)
    return store, auto


async def settled(auto: AutoZargon) -> None:
    """Wait until the turn that was started (if any) has been played."""
    if auto._task:
        await asyncio.wait_for(auto._task, timeout=5)


def test_the_last_hero_ends_the_turn_and_the_monsters_play(tmp_path, rig):
    rig(faces=("white",))                                    # no hits: the next round starts straight away
    async def go():
        store, auto = await table(tmp_path, orc("or1", 4, 17))      # across the stairway room from the heroes
        await actions.act(store, "end_turn", {})
        await settled(auto)
        s = store.get("game/state").data
        assert (s["round"], s["phase"], s["by"]) == (2, "heroes", "zargon")
        assert [s["monsters"]["or1"][k] for k in "xy"] != [4, 17]
    asyncio.run(go())


def test_it_plays_once_and_advances_to_round_two(tmp_path, rig):
    rig(reds=(15, 3, 3))
    async def go():
        store, auto = await table(tmp_path, orc("or1", 3, 15))
        await actions.act(store, "end_turn", {})
        await settled(auto)
        s = store.get("game/state").data
        assert s["phase"] == "heroes" and s["round"] == 2 and not s.get("pending")
        rev = s["rev"]
        auto.check()                                         # nothing is due: no second turn
        await settled(auto)
        assert store.get("game/state").data["rev"] == rev
    asyncio.run(go())


def test_with_the_setting_off_zargon_waits_for_go_and_turning_it_on_plays(tmp_path, rig):
    rig(faces=("white",))
    async def go():
        store, auto = await table(tmp_path, orc("or1", 0, 5), on=False)
        await actions.act(store, "end_turn", {})
        assert auto._task is None and store.get("game/state").data["phase"] == "zargon"
        await actions.act(store, "auto_zargon", {"on": True})
        await settled(auto)
        assert store.get("game/state").data["round"] == 2
    asyncio.run(go())


def test_claude_playing_the_turn_first_is_fine(tmp_path, rig):
    rig(faces=("white",))
    async def go():
        store, auto = await table(tmp_path, orc("or1", 0, 5))
        auto.pause = 0.05
        await actions.act(store, "end_turn", {})
        assert (await gm_tools.zargon_turn(store, []))["ok"]        # during the pause
        await settled(auto)
        s = store.get("game/state").data
        assert s["round"] == 2 and [s["monsters"]["or1"][k] for k in "xy"] == [0, 5]
    asyncio.run(go())


def test_a_bug_turns_it_off_and_the_board_asks_for_go(tmp_path, monkeypatch):
    def broken(*a, **kw):
        raise KeyError("oops")
    monkeypatch.setattr(auto_zargon, "play_turn", broken)

    async def go():
        store, auto = await table(tmp_path, orc("or1", 0, 5))
        await actions.act(store, "end_turn", {})
        await settled(auto)
        s = store.get("game/state").data
        assert s["autoZargon"] is False and next_step(s)["do"] == "zargon_turn"
        assert "Type go in Claude" in s["log"][-1]["m"]
    asyncio.run(go())


def test_escape_puts_the_caster_back_in_the_stored_quest_map(tmp_path):
    async def go():
        store = DocStore(tmp_path / "session.json")
        await start_quest(store, 8, "server")
        s = store.get_copy("game/state")
        s.update(phase="zargon", active=None, turn=None, zargonDone=False, autoZargon=True,
                 monsters={"balur": balur(0, 2, body=1)})
        auto = AutoZargon(store, pause=0)
        store.add_listener(auto)
        await store.set("game/state", s)
        await settled(auto)
        assert "balur" not in store.get("game/state").data["monsters"]
        q = store.get("zargon/quest8").data
        assert next([m["x"], m["y"]] for m in q["monsters"] if m["id"] == "balur") == q["escapeTo"]
    asyncio.run(go())


def test_the_setting_goes_with_the_party_to_the_next_quest(tmp_path):
    async def go():
        store, _ = await table(tmp_path)
        await start_quest(store, 2, "server")
        assert store.get("game/state").data["autoZargon"] is True
        await actions.act(store, "auto_zargon", {"on": False})
        await start_quest(store, 1, "server")
        assert not store.get("game/state").data.get("autoZargon")
    asyncio.run(go())


def test_a_save_left_on_zargons_turn_goes_on_when_the_server_starts(tmp_path, monkeypatch, rig):
    from fastapi.testclient import TestClient
    rig(faces=("white",))
    monkeypatch.setattr(auto_zargon, "PAUSE", 0)
    async def save():
        store, _ = await table(tmp_path, orc("or1", 0, 5))
        store._listeners.clear()                             # no listener: the server went down before he played
        await actions.act(store, "end_turn", {})
    asyncio.run(save())
    with TestClient(create_app(tmp_path / "session.json")) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "sub", "path": "game/state"})
        for _ in range(3):                                   # at most: the save as it was, then his turn
            if ws.receive_json()["data"]["round"] == 2:
                return
    raise AssertionError("Zargon did not play")


def test_a_quest_that_is_over_is_not_played():
    s = zturn(orc("or1", 0, 5))
    s["autoZargon"] = True
    for h in s["heroes"].values():
        h.update(alive=False, hp=0)
    after_change(s, QUEST, FX)
    assert next_step(s)["auto"] == "end_quest" and not plays_alone(s)
